"""Postgres owns artifact bytes, metadata and independently reviewed relationships."""

from dataclasses import asdict
from datetime import datetime

from psycopg.types.json import Jsonb

from .documents import Artifact, extract
from .domain import require_aware
from .entities import Edge, invoice, node
from .evidence import Evidence
from .ledger_store import read_ledger
from .temporal import Grant


def invoice_key(result):
    a = result.artifact
    numbers = {c.span.text for c in result.claims if c.kind == "invoice" and not c.uncertain}
    if len(numbers) != 1 or not a.issuer or not a.series:
        raise ValueError("one attested, scoped invoice required")
    return invoice(a.issuer, a.series, numbers.pop())


def submit(conn, a, *, confirmed_invoice=False, links=(), declared=()):
    """Trusted ingest. Server assigns the global commit sequence. Links expire with the source."""
    meta = asdict(a)
    raw = meta.pop("data")
    meta.pop("sequence")
    meta["recorded"] = a.recorded.isoformat()
    key = invoice_key(extract(a)) if confirmed_invoice else None
    approved = []
    for link in links:
        if (link.case, link.source, link.version, link.recorded) != (
            a.case,
            a.ref,
            a.version,
            a.recorded,
        ):
            raise ValueError("relationship must cite this source version")
        if link.relation == "reuse" or link.start not in declared or link.end not in declared:
            raise ValueError("invalid or reserved relationship")
        approved.append(link.payload())
    return conn.execute(
        "SELECT investigation.submit_artifact(%s,%s,%s,%s)",
        (Jsonb(meta), raw, Jsonb(approved), key),
    ).fetchone()[0]


def load(conn, case, cutoff, mark, *, ledger=None, customer=None):
    require_aware(cutoff)
    rows = conn.execute(
        "SELECT * FROM investigation.evidence_feed(%s,%s,%s)", (case, cutoff, mark)
    ).fetchall()
    if not rows:
        raise PermissionError("case or snapshot unavailable")
    grant = Grant("reviewer", case, rows[0][0])
    documents = []
    edges = []
    declared = set()
    for _, meta, seq, raw, links, reused in rows:
        if not meta:
            continue
        meta["recorded"] = datetime.fromisoformat(meta["recorded"])
        a = Artifact(**meta, data=bytes(raw), sequence=seq)
        documents.append(a)
        for data in links:
            edge = Edge.decode({**data, "sequence": seq})
            if (edge.case, edge.source, edge.version, edge.recorded) != (
                case,
                a.ref,
                a.version,
                a.recorded,
            ) or edge.relation == "reuse":
                raise ValueError("invalid canonical link")
            declared.update((edge.start, edge.end))
            edges.append(edge)
        if reused:
            key = invoice_key(extract(a))
            signal = node("overlap", case, a.ref)
            declared.update((key, signal))
            edges.append(
                Edge(
                    case,
                    "reuse/" + a.ref,
                    a.version,
                    seq,
                    a.recorded,
                    key,
                    "reuse",
                    signal,
                    a.ref,
                    a.recorded,
                )
            )
    packet = Evidence(documents, grant, cutoff, mark, ledger=ledger, customer=customer)
    return packet, packet.graph(edges, declared=declared)


class Review:
    """Use a fresh database read for every projection request, including historical replays."""

    def __init__(self, conn, case, cutoff, mark, index, projection, *, ledger_run=None):
        self.conn, self.case, self.cutoff, self.mark = conn, case, cutoff, mark
        self.index, self.projection = index, projection
        self.ledger_run = ledger_run

    def snapshot(self):
        ledger = read_ledger(self.conn, self.case, self.ledger_run) if self.ledger_run else None
        return load(self.conn, self.case, self.cutoff, self.mark, ledger=ledger)

    def rebuild(self):
        packet, graph = self.snapshot()
        self.index.rebuild(packet)
        self.projection.rebuild(graph)
        self.projection.load(graph, packet.grant)
        return packet, graph

    def search(self, query, **options):
        packet, _ = self.snapshot()
        return self.index.search(query, packet, packet.grant, **options)

    def walk(self, start, template, **options):
        packet, graph = self.snapshot()
        return self.projection.load(graph, packet.grant).walk(start, template, **options)
