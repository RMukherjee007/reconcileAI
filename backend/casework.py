"""Assemble a scoped, verifiable case and its reviewer-facing projections."""

from datetime import UTC
from time import perf_counter

from simulator.review import materialize

from .agent_tools import BoundTools, Snapshot, scoped
from .comparison_inputs import compare_packet
from .entities import Edge, Identity, resolve
from .evidence import Evidence
from .ledger import report
from .policy import LIBRARY, decide
from .retrieval import Query, Search
from .runtime import digest
from .temporal import Grant
from .workflow import Limits, Provider, Workflow


class FaultProvider(Provider):
    def __init__(self, fault):
        self.fault = fault
        self.attempt = 0

    def report(self, draft, stop):
        if self.fault == "forged":
            draft["amounts"][0]["minor"] += 100
        self.stop = stop
        self.attempt += 1
        if self.fault == "rate":
            raise ConnectionError
        if self.fault == "timeout" and self.attempt == 1:
            raise TimeoutError
        return draft

    def critic(self, draft, expected):
        if self.fault == "forged":
            return "approve"
        if self.fault == "timeout":
            # An approval delivered after cancellation must never publish.
            self.stop.wait(2)
            return "approve"
        return super().critic(draft, expected)


def build(case, source, actor, revision, replica=None):
    events, papers, statements, required, item, until = materialize(case, source)
    grant = Grant("reviewer", case, source.get("allow_overlap", True))
    start = perf_counter()
    ledger = report(events, grant, until, max(e.sequence for e in events))
    elapsed = {"ledger": 1000 * (perf_counter() - start)}
    packet = Evidence(
        papers, grant, until, max([0] + [x.sequence for x in papers + statements]), ledger=ledger
    )
    gaps = {x["reason"] for x in ledger["issues"]}
    if source["shared_credit"]:
        gaps.add("verify_credit_ownership")
    if item.product == "digital":
        gaps.add("download_receipt")
    if item.filing is None:
        gaps.add("timestamp_with_zone")
    if source["compromised"]:
        gaps.add("verify_account_actor")
    if any(p.withdrawn for p in papers):
        gaps.add("withdrawn_proof")
    if source.get("fault") == "ocr":
        gaps.add("ocr_failed")
    links = []
    if source["hub"]:
        for i in range(65):
            a, b = ("A", "B") if i == 0 else ("B", "A") if i == 1 else ("A", str(i))
            links.append(Edge(case, f"path{i:03d}", 1, 1, until, a, "replaces", b, "I", until))
    start = perf_counter()
    graph = packet.graph(links, declared={n for e in links for n in (e.start, e.end)})
    if replica:
        graph = replica.load(case, graph)
    path = graph.walk("A", "replacement") if links else None
    if path and path["truncated"]:
        gaps.add("truncated_path")
    elapsed["graph"] = 1000 * (perf_counter() - start)
    start = perf_counter()
    mode = "keyword" if source.get("fault") == "vector" or source.get("keyword_only") else "rules"
    index = None
    query = Query("invoice payment status delivery")
    try:
        if replica and mode != "keyword":
            index = replica.vector(case, packet)
            mode = "hybrid"
        hits = Search(packet, graph, index).run(query, mode=mode, k=20)
    except (TimeoutError, ConnectionError):
        mode = "keyword"
        hits = Search(packet, graph).run(query, mode=mode, k=20)
    elapsed["retrieval"] = 1000 * (perf_counter() - start)
    snap = Snapshot(
        actor,
        str(revision),
        packet,
        graph,
        (item,),
        tuple(required),
        tuple(statements),
        gaps=tuple(sorted(gaps)),
        ranked=tuple(h["id"] for h in hits["hits"]),
        retrieval=mode,
    )
    return snap, path, events, elapsed


def perform(
    case, source, actor, revision, key, journal, guard, *, pause=None, provider=None, frozen=None
):
    snap, path, events, elapsed = frozen or build(case, source, actor, revision)
    snap = scoped(snap)
    p = snap.packet
    fault = source.get("fault")

    def load():
        guard()
        return snap

    tools = BoundTools(load)

    def transport(name, **kw):
        if name == "graph" and fault == "graph":
            raise TimeoutError
        if name == "transactions" and fault == "unavailable":
            raise ConnectionError
        return tools.read(name, **kw)

    worker = Workflow(
        tools,
        key,
        journal=journal,
        provider=provider or FaultProvider(fault),
        optional_graph=True,
        transport=transport,
        limits=Limits(seconds=0.6, reserve=0.05, model_seconds=0.6)
        if fault == "timeout"
        else Limits(tokens=1 if fault == "budget" else 16000),
    )
    result = worker.run(pause_after=pause)
    if pause:
        return result
    guard()
    result["budget"] = {"tokens": worker.limits.tokens, "seconds": worker.limits.seconds}
    result["timing_ms"] = elapsed
    result["retrieval"] = snap.retrieval
    result["cutoff"] = p.cutoff.isoformat()
    result["graph_path"] = path
    ledger = p.ledger
    policy = decide(LIBRARY, snap.items[0], p.cutoff)
    result["policy"] = {
        k: policy[k] for k in ("status", "deadlines", "applied", "excluded", "requests")
    }
    result["policy"]["triggers"] = policy["basis"]["triggers"]
    result["issues"] = sorted(snap.gaps)
    timeline = []
    for r in ledger["timeline"]:
        timeline.append(
            dict(
                ref=r["ref"],
                kind=r["kind"],
                occurred=r["utc"],
                recorded=r["recorded"],
                amount=r["amount"],
                currency=r["currency"],
                source=r["source"],
                state=r["state"] or ("settled" if r["amount"] else "recorded"),
                line=r["line"],
            )
        )
    for r in snap.supplement:
        if any(
            t["source"] == r.source and t["ref"] == r.ref and t["kind"] == r.kind for t in timeline
        ):
            continue
        if r.kind == "reuse" and fault == "graph":
            continue
        timeline.append(
            dict(
                ref=r.ref,
                kind=r.kind,
                occurred=r.at.astimezone(UTC).isoformat(),
                recorded=r.recorded.isoformat(),
                source=r.source,
                line=r.scope.line,
                state="verified" if r.verified else "unverified",
            )
        )
    result["timeline"] = sorted(timeline, key=lambda x: x["occurred"] or "")
    result["graph"] = (
        []
        if fault == "graph"
        else [
            {
                "from": case,
                "to": row["ref"],
                "kind": row["kind"],
                "source": row["source"],
                "strength": "possible"
                if row["kind"] == "reuse" or row["state"] == "unverified"
                else "recorded",
            }
            for row in result["timeline"]
            if row["kind"] != "coverage"
        ]
    )
    if fault != "graph":
        result["graph"].extend(
            {
                "from": edge.start,
                "to": edge.end,
                "kind": edge.relation,
                "source": edge.source,
                "strength": "recorded" if edge.verified else "possible",
            }
            for edge in snap.graph.edges.values()
        )
    result["documents"] = [
        {
            "ref": ref,
            "id": digest([case, ref]),
            "version": a.version,
            "source": a.source,
            "recorded": a.recorded.isoformat(),
            "status": "extraction_failed" if fault == "ocr" else p.files[ref].status,
            "translated": bool(a.translation),
            "content": a.checksum,
        }
        for ref, a in p.active.items()
    ]
    result["lineage"] = ledger["replacements"]
    result["lines"] = ledger["lines"] if ledger["disposition"] != "withhold" else []
    result["attempts"] = sum(count for _, count in ledger["attempts"])
    result["identity"] = "guest" if source["guest"] else "unconfirmed"
    if source["device"] or source["compromised"]:
        attributes = {"device": source["device"]} if source["device"] else {"verified_id": "buyer"}
        profiles = [Identity("buyer", attributes, p.cutoff, compromised=source["compromised"])]
        if source["device"]:
            profiles.append(Identity("other", attributes, p.cutoff))
        if resolve(attributes, profiles, p.cutoff)["actor"]:
            result["identity"] = "verified"
    visible = [r for r in snap.supplement if r.kind != "reuse" or fault != "graph"]
    checks = compare_packet(
        p,
        snap.graph if fault != "graph" else None,
        bindings=dict(snap.bindings),
        supplement=visible,
        required=snap.required,
    )
    result["gaps"] = sorted(
        set(checks["requests"]) | (set(snap.gaps) & {"signed_receipt", "authorized_recipient"})
    )
    result["observations"] = [
        {
            "id": f["id"],
            "revision": f["revision"],
            "state": str(f["state"]),
            "reason": f["reason"],
            "line": f["scope"]["line"],
            "refs": [
                r["citation"].split("/", 1)[-1].split("@")[0] for r in f["sides"] + f["explanation"]
            ],
        }
        for f in checks["findings"]
    ]
    return result
