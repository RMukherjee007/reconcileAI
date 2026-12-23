"""Convert approved WP3 claims and ledger rows into attributed comparisons."""

from collections import defaultdict
from datetime import datetime

from .contradictions import Scope, Statement, detect
from .entities import node

POLARITY = {
    "not delivered": "not_delivered",
    "never delivered": "not_delivered",
    "never arrived": "not_received",
    "not received": "not_received",
    "not shipped": "not_shipped",
    "never shipped": "never_shipped",
    "did not ship": "not_shipped",
    "has shipped": "shipped",
    "delivery confirmed": "delivered",
    "settled refund": "settled",
    "settled capture": "settled",
}


def normalize(packet, graph=None, bindings=None):
    """Bindings are verified local document-to-item assignments from the caller's snapshot."""
    case = packet.grant.case_id
    bindings = bindings or {}
    rows = []
    postings = defaultdict(list)
    if packet.ledger:
        ledger = packet.ledger
        booked = {tuple(c) for leg in ledger["legs"] for c in leg["citations"]}
        for r in ledger["timeline"]:
            if r["kind"] in ("refund", "capture", "settlement") and not r["withdrawn"]:
                postings[r["key"]].append(r)
    by_key = {}
    for key, history in postings.items():
        accounts = {(x["source"], x["account"], x["leg"]) for x in history}
        if len(accounts) != 1:
            continue
        row = history[-1]
        scope = Scope(case, key, leg=row["leg"], line=row["line"], quantity=row["quantity"])
        by_key[key] = scope
        # Ledger marks and evidence marks belong to separate streams. Ledger rows
        # have already passed ledger_feed and are admitted with this packet.
        metadata = dict(
            scope=scope,
            ref=row["ref"],
            source=row["source"],
            at=packet.cutoff,
            recorded=datetime.fromisoformat(row["recorded"]),
            sequence=max(1, packet.mark),
            complete=ledger["disposition"] != "withhold" and not row["order_uncertain"],
            anchor=("ledger", row["account"], row["sequence"]),
        )
        state = row["state"] or "settled"
        rows.append(Statement(kind="status", value=state, **metadata))
        if state == "settled" and (row["source"], row["account"], row["ref"]) in booked:
            rows.append(
                Statement(kind="amount", value=row["amount"], currency=row["currency"], **metadata)
            )

    for checksum, refs in packet.contents.items():
        # A submission channel alone does not identify the original author.
        for ref in refs:
            a = packet.active[ref]
            if a.original_sender and a.data:
                rows.append(
                    Statement(
                        Scope(case, checksum),
                        "originator",
                        a.original_sender,
                        ref,
                        a.source,
                        a.recorded,
                        a.recorded,
                        a.sequence,
                        a.version,
                        anchor=(checksum,),
                    )
                )
    for c in packet.claims:
        if c.kind not in ("status", "amount", "serial"):
            continue
        s = c.span
        if not packet.verify(c, packet.active.values(), packet.grant):
            raise ValueError("unresolvable source")
        a = packet.active[s.ref]
        extraction = packet.files[s.ref]
        fields = extraction.claims
        # An explicit timestamp applies only to statements on the same line.
        page = extraction.pages[s.page - 1]
        line_start = page.rfind("\n", 0, s.start) + 1
        line_end = page.find("\n", s.end)
        if line_end < 0:
            line_end = len(page)
        stamps = {
            x.value
            for x in fields
            if x.kind == "date"
            and x.span.page == s.page
            and line_start <= x.span.start < line_end
            and "T" in x.value
        }
        at = datetime.fromisoformat(next(iter(stamps))) if len(stamps) == 1 else packet.cutoff
        timing_clear = len(stamps) <= 1 and not {"unknown_timezone", "invalid_date"}.intersection(
            extraction.issues
        )
        if (
            not stamps
            and c.kind == "status"
            and c.value
            not in {"settled", "failed", "pending", "settled capture", "settled refund", "refunded"}
        ):
            at = a.recorded
        ids = {x.value for x in fields if x.kind == "transaction"}
        key = c.subject or (next(iter(ids)) if len(ids) == 1 else "")
        scope = by_key.get(key)
        verified = bool(scope)
        if scope is None:
            scope = bindings.get((s.ref, s.version))
            verified = scope is not None
            if scope and scope.case != case:
                raise PermissionError("foreign binding")
        if scope is None:
            orders = {x.value for x in fields if x.kind == "order"}
            if len(orders) > 1 or not key:
                continue
            scope = Scope(case, key, order=next(iter(orders), ""))
        currency = ""
        value = c.value
        if c.kind == "amount":
            currency, amount = c.value.split()
            value = int(amount)
        elif c.kind == "status":
            value = POLARITY.get(c.value, c.value)
        rows.append(
            Statement(
                scope,
                c.kind,
                value,
                s.ref,
                s.source,
                at,
                a.recorded,
                a.sequence,
                s.version,
                s.text,
                currency,
                certain=not c.uncertain and timing_clear,
                verified=verified,
                anchor=(s.checksum, s.page, s.start, s.end),
            )
        )
    if graph is not None:
        if (graph.grant, graph.cutoff, graph.mark) != (packet.grant, packet.cutoff, packet.mark):
            raise PermissionError("different graph scope")
        if packet.grant.allow_overlap:
            allowed = graph.walk(node("dispute", case), "invoice")["refs"]
            for ref in allowed:
                edge = graph.edges[ref]
                if edge.relation != "reuse":
                    continue
                a = packet.active.get(edge.source)
                if not a or edge.version != a.version:
                    raise ValueError("stale reuse evidence")
                rows.append(
                    Statement(
                        Scope(case, edge.start),
                        "reuse",
                        "overlap",
                        a.ref,
                        "aggregate",
                        edge.recorded,
                        edge.recorded,
                        edge.sequence,
                        a.version,
                        anchor=(a.checksum,),
                    )
                )
    return rows


def compare_packet(packet, graph=None, *, bindings=None, supplement=(), **options):
    rows = normalize(packet, graph, bindings)
    return detect([*rows, *supplement], packet.grant, packet.cutoff, packet.mark, **options)
