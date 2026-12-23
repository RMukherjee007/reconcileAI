"""Reproducible retrieval over one authorized evidence snapshot."""

import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import asdict, dataclass
from time import monotonic

from .documents import authorized
from .projections import StaleProjection
from .runtime import digest


@dataclass(frozen=True)
class Query:
    text: str
    subject: str = ""
    kinds: tuple[str, ...] = ()
    start: str = ""
    route: str = ""


MODES = ("rules", "keyword", "vector", "hybrid", "graph", "graph_hybrid", "temporal", "reranked")


def tokens(text):
    return re.findall(r"\w+", text.casefold())


def lexical(query, records):
    """BM25 with one field per authorized, independently sourced span."""
    counts = {
        k: Counter(tokens(f"{c.kind} {c.subject} {c.span.translation or c.span.text}"))
        for k, c in records.items()
    }
    n = len(counts)
    avg = sum(c.total() for c in counts.values()) / max(1, n)
    scores = Counter()
    for term in sorted(set(tokens(query.text))):
        hits = {k: c for k, c in counts.items() if c[term]}
        idf = math.log(1 + (n - len(hits) + 0.5) / (len(hits) + 0.5))
        for k, c in hits.items():
            tf = c[term]
            scores[k] += idf * (tf * 2.2) / (tf + 1.2 * (0.25 + 0.75 * c.total() / avg))
    return scores


def rules(query, records):
    """Transient SQL reference. Only already-authorized, version-verified rows enter SQL."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE span(id TEXT PRIMARY KEY, kind TEXT, subject TEXT, val TEXT)")
        db.executemany(
            "INSERT INTO span VALUES(?,?,?,?)",
            [(key, c.kind, c.subject, c.value) for key, c in records.items()],
        )
        db.execute("CREATE TABLE kind_filter(name TEXT PRIMARY KEY)")
        db.executemany("INSERT OR IGNORE INTO kind_filter VALUES(?)", [(k,) for k in query.kinds])
        return dict(
            db.execute(
                """
          SELECT id, 1.0 + (subject=:subject AND subject<>'') + (val=:subject AND val<>'')
          FROM span WHERE (:subject='' OR subject=:subject OR val=:subject)
          AND (NOT EXISTS(SELECT 1 FROM kind_filter) OR kind IN (SELECT name FROM kind_filter))
        """,
                {"subject": query.subject},
            )
        )


def ranked(scores):
    return sorted(scores, key=lambda k: (-scores[k], k))


def fuse(arms, records):
    scores = Counter()
    for scores_by_id in arms:
        # Repeated spans in a single file should not bury independent sources.
        sources = {}
        for key in ranked(scores_by_id):
            position = sources.setdefault(records[key].span.checksum, len(sources) + 1)
            scores[key] += 1 / (60 + position)
    return scores


class Search:
    def __init__(self, packet, graph=None, index=None):
        authorized(packet.grant, packet.grant.case_id)
        if graph and (packet.grant, packet.cutoff, packet.mark) != (
            graph.grant,
            graph.cutoff,
            graph.mark,
        ):
            raise StaleProjection("graph and evidence are not aligned")
        self.packet = packet
        self.graph = graph
        self.index = index
        self.records = {}
        for c in packet.claims:
            if c.uncertain:
                continue
            if not packet.verify(c, packet.active.values(), packet.grant):
                raise StaleProjection("source changed")
            self.records[digest(asdict(c))] = c

    def run(self, query, *, mode="rules", k=5):
        start = monotonic()
        if mode not in MODES or not 1 <= k <= 100:
            raise ValueError("invalid search settings")
        packet = self.packet
        records = self.records
        components = {}
        path = None
        missing = []
        if mode == "rules":
            components["rules"] = rules(query, records)
        if mode not in ("graph", "rules", "vector"):
            components["keyword"] = lexical(query, records)
        if mode not in ("graph", "rules", "keyword"):
            if not self.index:
                raise StaleProjection("missing vector projection")
            hits = self.index.search(query.text, packet, packet.grant, limit=max(1, len(records)))
            components["vector"] = {digest(asdict(c)): score for c, score in hits}
            if set(components["vector"]) != set(records):
                raise StaleProjection("incomplete search projection")
        if mode in ("graph", "graph_hybrid", "temporal", "reranked"):
            if not self.graph or not query.route or not query.start:
                raise ValueError("missing graph route")
            path = self.graph.walk(query.start, query.route)
            edges = [self.graph.edges[r] for r in path["refs"]]
            linked = {}
            for position, e in enumerate(edges, 1):
                if e.ref.startswith("posting/") and packet.ledger:
                    postings = [
                        r
                        for r in packet.ledger["timeline"]
                        if r["ref"] == e.source and r["sequence"] == e.sequence
                    ]
                    if len(postings) == 1:
                        subject = postings[0]["key"]
                        for claim in records.values():
                            if claim.subject == subject or (
                                claim.kind == "transaction" and claim.value == subject
                            ):
                                linked.setdefault(claim.span.checksum, 1 / position)
                        continue
                if e.source not in packet.active:
                    missing.append(e.ref)
                    continue
                if packet.active[e.source].version != e.version:
                    raise StaleProjection("graph edge references an obsolete version")
                linked.setdefault(packet.active[e.source].checksum, 1 / position)
            components["graph"] = {
                i: linked[c.span.checksum] for i, c in records.items() if c.span.checksum in linked
            }
        if mode in ("temporal", "reranked"):
            related = set(components["graph"]) | set(components["keyword"])
            components["time"] = {
                key: 1
                / (
                    1
                    + (
                        packet.cutoff - packet.active[records[key].span.ref].recorded
                    ).total_seconds()
                    / 86400
                )
                for key in related
            }
        scores = (
            next(iter(components.values()))
            if len(components) == 1
            else fuse(components.values(), records)
        )
        if mode == "reranked":
            # Explicit scope and predicate affinity followed by corroborated graph support.
            for key in scores:
                c = records[key]
                scores[key] += 0.04 * bool(query.subject and query.subject in (c.subject, c.value))
                scores[key] += 0.025 * (c.kind in query.kinds) + 0.01 * (key in components["graph"])
        unique = set()
        results = []
        for key in ranked(scores):
            c = records[key]
            if c.span.checksum in unique:
                continue
            unique.add(c.span.checksum)
            if len(results) < k:
                results.append(
                    {
                        "claim": asdict(c),
                        "score": scores[key],
                        "id": key,
                        "components": {arm: v[key] for arm, v in components.items() if key in v},
                    }
                )
        return {
            "hits": results,
            "trace": {
                "mode": mode,
                "k": k,
                "reranker": "scope-v1" if mode == "reranked" else None,
                "query_digest": digest(asdict(query)),
                "snapshot": packet.version,
                "cutoff": packet.cutoff.isoformat(),
                "watermark": packet.mark,
                "model": self.index.model.version if "vector" in components else None,
                "graph": self.graph.version if path else None,
                "path": path,
                "missing": sorted(set(missing)),
                "truncated": len(unique) > k or bool(path and path["truncated"]),
                "eligible": len(records),
                "elapsed_ms": (monotonic() - start) * 1000,
            },
        }
