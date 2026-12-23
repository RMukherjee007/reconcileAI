"""Local, version-bound exact vector, embedded Qdrant and Neo4j adapters."""

import json
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from .documents import authorized
from .entities import Edge, Graph
from .runtime import digest


class StaleProjection(RuntimeError):
    pass


class MiniLM:
    version = "all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41"

    def __init__(self, path=None):
        from sentence_transformers import SentenceTransformer

        path = path or Path(__file__).resolve().parents[1] / ".local-services/minilm"
        self.model = SentenceTransformer(
            str(path), local_files_only=True, device="cpu", trust_remote_code=False
        )

    def encode(self, texts):
        return self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False).tolist()


class Index:
    """A projection contains only approved claims for one immutable input manifest."""

    def __init__(self, model, client):
        self.model = model
        self.client = client
        self.collection = None
        self.key = None

    def rebuild(self, packet):
        from uuid import uuid4

        from qdrant_client import models

        self.key = None
        if self.collection:
            self.client.delete_collection(self.collection)
            self.collection = None
        self.ids = {}
        for claim in packet.claims:
            if not claim.uncertain and packet.verify(claim, packet.active.values(), packet.grant):
                self.ids[str(UUID(digest(asdict(claim))[:32]))] = claim
        self.vectors = {}
        if self.ids:
            vectors = self.model.encode(
                [c.kind + " " + (c.span.translation or c.span.text) for c in self.ids.values()]
            )
            self.vectors = dict(zip(self.ids, vectors, strict=True))
            self.collection = "rai_" + uuid4().hex
            self.client.create_collection(
                self.collection,
                vectors_config=models.VectorParams(
                    size=len(vectors[0]), distance=models.Distance.COSINE
                ),
            )
            self.client.upsert(
                self.collection,
                points=[
                    models.PointStruct(
                        id=i,
                        vector=vector,
                        payload={
                            "snapshot": packet.version,
                            "model": self.model.version,
                            "source": self.ids[i].span.ref,
                            "version": self.ids[i].span.version,
                        },
                    )
                    for i, vector in self.vectors.items()
                ],
                wait=True,
            )
            if self.client.count(self.collection, exact=True).count != len(self.ids):
                raise StaleProjection("incomplete vector rebuild")
        self.key = (packet.version, self.model.version)

    def search(self, query, packet, grant, *, limit=5, exact=False):
        authorized(grant, packet.grant.case_id)
        if grant != packet.grant or self.key != (packet.version, self.model.version):
            raise StaleProjection("rebuild for current evidence and permissions")
        if not self.ids or limit < 1:
            return []
        vector = self.model.encode([query])[0]
        if exact:
            from math import sqrt

            def cosine(v):
                denom = sqrt(sum(x * x for x in vector) * sum(x * x for x in v))
                return sum(x * y for x, y in zip(vector, v, strict=True)) / denom if denom else 0

            hits = sorted(((i, cosine(v)) for i, v in self.vectors.items()), key=lambda p: -p[1])
        else:
            from qdrant_client import models

            points = self.client.query_points(
                self.collection,
                query=vector,
                limit=min(limit, len(self.ids)),
                query_filter=models.Filter(
                    must=[
                        models.FieldCondition(key=k, match=models.MatchValue(value=value))
                        for k, value in zip(("snapshot", "model"), self.key, strict=True)
                    ]
                ),
            ).points
            hits = []
            for point in points:
                claim = self.ids.get(point.id)
                if (
                    not claim
                    or point.payload.get("version") != claim.span.version
                    or point.payload.get("source") != claim.span.ref
                ):
                    raise StaleProjection("incorrect vector provenance")
                hits.append((point.id, point.score))
        return [
            (self.ids[i], score)
            for i, score in hits[:limit]
            if i in self.ids and self.ids[i] in packet.claims
        ]


class NeoProjection:
    """A private scope per worker. Projection rebuild and manifest switch are atomic."""

    def __init__(self, driver, scope):
        self.driver = driver
        self.scope = scope

    def rebuild(self, graph):
        def write(tx):
            tx.run("MATCH (n:RAI {scope:$scope}) DETACH DELETE n", scope=self.scope).consume()
            tx.run(
                "CREATE (:RAI:Manifest {scope:$scope, version:$version})",
                scope=self.scope,
                version=graph.version,
            ).consume()
            tx.run(
                "UNWIND $nodes AS id CREATE (:RAI:Entity {scope:$scope,id:id})",
                scope=self.scope,
                nodes=sorted(graph.nodes),
            ).consume()
            tx.run(
                """UNWIND $links AS link
                MATCH (a:RAI:Entity {scope:$scope,id:link.start}), (b:RAI:Entity {scope:$scope,id:link.end})
                CREATE (a)-[:RELATED {kind:link.kind, verified:link.verified, data:link.data}]->(b)""",
                scope=self.scope,
                links=[
                    {
                        "start": e.start,
                        "end": e.end,
                        "kind": e.relation,
                        "verified": e.verified,
                        "data": json.dumps(e.payload(), sort_keys=True),
                    }
                    for e in graph.edges.values()
                ],
            ).consume()

        with self.driver.session() as session:
            session.execute_write(write)

    def load(self, expected, grant):
        authorized(grant, expected.grant.case_id)
        if expected.grant != grant:
            raise PermissionError("changed access")

        def read(tx):
            item = tx.run(
                "MATCH (m:RAI:Manifest {scope:$scope}) RETURN m.version AS version",
                scope=self.scope,
            ).single()
            if not item or item["version"] != expected.version:
                raise StaleProjection("graph manifest changed")
            nodes = {
                row["id"]
                for row in tx.run(
                    "MATCH (n:RAI:Entity {scope:$scope}) RETURN n.id AS id", scope=self.scope
                )
            }
            records = list(
                tx.run(
                    """MATCH (a:RAI:Entity {scope:$scope})-[r:RELATED]->(b:RAI:Entity {scope:$scope})
               RETURN a.id AS a,b.id AS b,r.data AS data,r.kind AS kind,r.verified AS verified""",
                    scope=self.scope,
                )
            )
            if nodes != expected.nodes or len(records) != len(expected.edges):
                raise StaleProjection("node or edge count mismatch")
            seen = {}
            for r in records:
                data = json.loads(r["data"])
                ref = data["ref"]
                if (
                    ref in seen
                    or ref not in expected.edges
                    or data != expected.edges[ref].payload()
                    or (r["a"], r["b"], r["kind"], r["verified"])
                    != (data["start"], data["end"], data["relation"], data["verified"])
                ):
                    raise StaleProjection("edge mismatch")
                seen[ref] = Edge.decode(data)
            return Graph(nodes, seen.values(), grant, expected.cutoff, expected.mark)

        with self.driver.session() as session:
            return session.execute_read(read)
