"""Read-only assembly. Ranked context never limits the search for contrary evidence."""

from .comparison_inputs import compare_packet
from .contradictions import check_draft
from .policy import LIBRARY, rank, resolve
from .retrieval import Search
from .runtime import digest


def assess(
    packet,
    graph,
    items,
    query,
    *,
    mode="rules",
    index=None,
    k=5,
    bindings=None,
    supplement=(),
    required=(),
    drafts=(),
    previous=None,
):
    policy = resolve(LIBRARY, items, packet.cutoff)
    retrieval = Search(packet, graph, index).run(query, mode=mode, k=k)
    comparison = compare_packet(
        packet,
        graph,
        bindings=bindings,
        supplement=supplement,
        required=required,
        previous=previous,
    )
    decisions = [
        check_draft(policy[line], topic, value)
        if line in policy
        else {"line": line, "blocked": True, "requests": ["applicable_policy"], "citations": []}
        for line, topic, value in drafts
    ]
    requests = set(comparison["requests"])
    if packet.ledger is None or packet.ledger["disposition"] == "withhold":
        requests.add("complete_payment_and_refund_history")
    elif packet.ledger["disposition"] == "escalate":
        requests.add("ledger_review")
    if not retrieval["hits"]:
        requests.add("relevant_evidence")
    if graph.repairs:
        requests.add("repair_graph_links")
    if not packet.claims:
        requests.add("case_evidence")
    for file in packet.files.values():
        requests.update(file.requests)
    if not policy:
        requests.add("order_lines")
    for decision in policy.values():
        requests.update(decision["requests"])
        if any(x["timely"] is False for x in decision["deadlines"].values()):
            requests.add("late_filing_review")
    for decision in decisions:
        requests.update(decision.get("requests", []))
    if retrieval["trace"]["missing"]:
        requests.add("resolve_graph_sources")
    if retrieval["trace"]["path"] and retrieval["trace"]["path"]["truncated"]:
        requests.add("complete_graph_search")
    blocked = bool(requests or comparison["escalate"] or any(d["blocked"] for d in decisions))
    ranking = (
        {line: rank(decision, query.text, index.model) for line, decision in policy.items()}
        if index and retrieval["trace"]["model"]
        else {}
    )
    manifest = {
        "snapshot": packet.version,
        "ledger": packet.ledger["watermark"] if packet.ledger else None,
        "graph": graph.version,
        "policy": {line: p["version"] for line, p in policy.items()},
        "rules": "comparisons-v1",
        "ranking": mode,
        "k": k,
        "comparison": digest(comparison),
        "query": retrieval["trace"]["query_digest"],
        "embedding": retrieval["trace"]["model"],
        "reranker": retrieval["trace"]["reranker"],
        "hits": [h["id"] for h in retrieval["hits"]],
        "drafts": digest(decisions),
    }
    return {
        "policy": policy,
        "policy_rank": ranking,
        "context": retrieval,
        "comparison": comparison,
        "drafts": decisions,
        "requests": sorted(requests),
        "manifest": manifest,
        "disposition": "withhold" if blocked else "human_review",
    }


def review_case(review, items, query, **options):
    """Load projected relationships only after rechecking the canonical evidence and grant."""
    packet, expected = review.snapshot()
    graph = review.projection.load(expected, packet.grant)
    return assess(packet, graph, items, query, index=review.index, **options)


def assess_observations(records, documents, grant, cutoff, mark, *, region, region_ref, proofs=()):
    """Connect the original single-parcel simulator to the scoped Phase 4 rules path."""
    from .contradictions import Scope, Statement
    from .domain import Kind
    from .events import opening_postings
    from .evidence import Evidence
    from .ledger import report
    from .policy import Item
    from .retrieval import Query
    from .temporal import select

    case = grant.case_id
    view = select(records, case, cutoff, mark, grant)

    def single(kind):
        rows = view.of(kind)
        if len(rows) > 1:
            raise ValueError("explicit line mapping required")
        return rows[0] if rows else None

    order, complaint = single(Kind.ORDER), single(Kind.COMPLAINT)
    scan, receipt = single(Kind.DELIVERY), single(Kind.RECEIPT)
    invoice = single(Kind.INVOICE)
    scope = Scope(case, "parcel", order=order.ref if order else "", line="single")
    item = Item(
        scope.line,
        order.occurred if order else None,
        complaint.occurred if complaint else None,
        region,
        region_ref,
        category=complaint.value if complaint else "",
        purchase_ref=scope.order,
        filing_ref=complaint.ref if complaint else "",
        proofs=proofs,
    )
    supplement = []

    def add(row, kind, value):
        supplement.append(
            Statement(
                scope, kind, value, row.ref, row.source, row.occurred, row.recorded, row.sequence
            )
        )

    if order:
        add(order, "destination", order.value)
    if scan:
        add(scan, "location", scan.value)
    if (
        scan
        and receipt
        and receipt.parent == scan.ref
        and receipt.occurred >= scan.occurred
        and receipt.value == "verified"
    ):
        add(receipt, "delivery", "verified_receipt")
    for signal in view.of(Kind.REUSE):
        if invoice and signal.parent == invoice.ref:
            add(signal, "reuse", "overlap")
    sources = {r.ref: r for r in view.records if r.kind != Kind.REUSE}
    approved = [
        a
        for a in documents
        if a.case == case
        and a.ref in sources
        and (a.source, a.sequence, a.recorded)
        == (sources[a.ref].source, sources[a.ref].sequence, sources[a.ref].recorded)
    ]
    ledger = report(opening_postings(view.records), grant, cutoff, mark)
    packet = Evidence(approved, grant, cutoff, mark, ledger=ledger)
    return assess(
        packet,
        packet.graph(),
        [item],
        Query("delivery receipt", kinds=("status", "message", "zone")),
        supplement=supplement,
        required=(scope,),
    )
