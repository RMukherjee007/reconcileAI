"""Scoped graph and vector projections for the synthetic review outbox."""

from threading import RLock

from .projections import Index, NeoProjection, StaleProjection


class ReviewIndex:
    def __init__(self, driver, model, client):
        self.driver = driver
        self.client = client
        self.model = model
        self.indexes = {}
        self.lock = RLock()

    def graph(self, case):
        return NeoProjection(self.driver, "delivery-" + case)

    def project(self, case, target, snap):
        with self.lock:
            if target == "graph":
                self.graph(case).rebuild(snap.graph)
            else:
                self.indexes.setdefault(case, Index(self.model, self.client)).rebuild(snap.packet)

    def load(self, case, expected):
        with self.lock:
            graph = self.graph(case)
            try:
                return graph.load(expected, expected.grant)
            except StaleProjection:
                graph.rebuild(expected)
                return graph.load(expected, expected.grant)

    def vector(self, case, packet):
        with self.lock:
            index = self.indexes.setdefault(case, Index(self.model, self.client))
            if index.key != (packet.version, self.model.version):
                index.rebuild(packet)
            return index

    def purge(self, case):
        with self.lock:
            index = self.indexes.get(case)
            if index and index.collection and self.client.collection_exists(index.collection):
                self.client.delete_collection(index.collection)
                if self.client.collection_exists(index.collection):
                    raise StaleProjection("Deletion pending")
            self.indexes.pop(case, None)
            with self.driver.session() as session:
                scope = self.graph(case).scope
                session.run("MATCH (n:RAI {scope:$scope}) DETACH DELETE n", scope=scope).consume()
                if session.run(
                    "MATCH (n:RAI {scope:$scope}) RETURN count(n) AS n", scope=scope
                ).single()["n"]:
                    raise StaleProjection("Deletion pending")
