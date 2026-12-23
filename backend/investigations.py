"""V1 deterministic, review-only packet for a single IN/INR shipment."""

from dataclasses import asdict

from .domain import IncompleteLedger, Kind, Snapshot, reconcile
from .requirements import V1, Need


def display_value(row):
    """Free-form messages and private invoice identifiers stay out of the review packet."""
    if row.kind == Kind.INVOICE:
        return "[issuer reference withheld]"
    if row.kind == Kind.MERCHANT and row.value not in {"delivered", "not_shipped"}:
        return "[merchant text withheld]"
    if row.kind == Kind.COMPLAINT and row.value != V1.category:
        return "[customer text withheld]"
    return row.value


def investigate(view: Snapshot) -> dict:
    records = view.records
    timeline = [
        {
            **asdict(row),
            "value": display_value(row),
            "kind": row.kind.value,
            "occurred": row.occurred.isoformat(),
            "recorded": row.recorded.isoformat(),
        }
        for row in records
    ]
    packet = {
        "case_id": view.case_id,
        "cutoff": view.cutoff.isoformat(),
        "watermark": view.watermark,
        "timeline": timeline,
        "policy": None,
        "balance": None,
        "findings": [],
        "requests": [],
        "execution": "completed",
        "disposition": "withhold",
    }
    requests = packet["requests"]
    findings = packet["findings"]

    def finding(code, *rows):
        findings.append({"code": code, "citations": [row.ref for row in rows]})

    # The first slice accepts one order, one shipment and a single issuer invoice.
    for kind in (Kind.ORDER, Kind.DELIVERY, Kind.RECEIPT, Kind.INVOICE):
        if len(view.of(kind)) > 1:
            requests.append("resolve_multiple_" + kind.value)
            return packet

    requests.extend(V1.missing(view, Need.REQUIRED))
    try:
        packet["balance"] = asdict(reconcile(view))
    except IncompleteLedger as gap:
        if str(gap) not in requests:
            requests.append(str(gap))

    orders = view.of(Kind.ORDER)
    complaints = view.of(Kind.COMPLAINT)
    if any(row.value != V1.category for row in complaints):
        requests.append("unsupported_dispute_category")
        return packet
    if orders and orders[0].occurred < V1.effective:
        requests.append("applicable_policy")
        packet["disposition"] = "escalate"
        return packet
    if orders:
        packet["policy"] = V1.version
        order = orders[0]
        scans = view.of(Kind.DELIVERY)
        receipts = view.of(Kind.RECEIPT)
        delivery_gaps = V1.missing(view, Need.DELIVERY)
        if not scans:
            requests.append(delivery_gaps[0])
        elif scans[0].occurred < order.occurred:
            finding("delivery_before_order", order, scans[0])
            requests.append("verify_shipment_history")
        elif scans[0].value != order.value:
            finding("destination_mismatch", order, scans[0])
            requests.append("destination_authorization")
        elif (
            not receipts
            or receipts[0].parent != scans[0].ref
            or receipts[0].value != "verified"
            or receipts[0].occurred < scans[0].occurred
        ):
            finding("scan_only", scans[0])
            requests.append(delivery_gaps[0] if delivery_gaps else "recipient_proof")
        else:
            finding("verified_receipt", order, scans[0], receipts[0])

    for claim in view.of(Kind.MERCHANT):
        finding("merchant_claim", claim)
    invoices = view.of(Kind.INVOICE)
    for signal in view.of(Kind.REUSE):
        if invoices and signal.parent == invoices[0].ref:
            finding("invoice_reuse_signal", invoices[0], signal)
            requests.append("issuer_confirmation")
        else:
            requests.append("invoice_linkage")

    if any(
        f["code"] in {"destination_mismatch", "invoice_reuse_signal", "delivery_before_order"}
        for f in findings
    ):
        requests.extend(V1.missing(view, Need.CLARIFICATION))
        packet["disposition"] = "escalate"
    elif requests:
        packet["disposition"] = "request_evidence"
    else:
        packet["disposition"] = "ready_for_human_review"
    return packet
