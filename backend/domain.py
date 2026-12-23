"""Typed values for one synthetic physical-goods dispute. All amounts in paise."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Kind(StrEnum):
    ORDER = "order"
    CAPTURE = "settled_capture"
    REFUND = "settled_refund"
    COVERAGE = "ledger_complete_through"
    COMPLAINT = "complaint"
    DELIVERY = "delivery_scan"
    RECEIPT = "verified_receipt"
    MERCHANT = "merchant_statement"
    INVOICE = "invoice"
    REUSE = "invoice_overlap"


AUTHORITY = {
    Kind.ORDER: "orders",
    Kind.CAPTURE: "ledger",
    Kind.REFUND: "ledger",
    Kind.COVERAGE: "ledger",
    Kind.COMPLAINT: "customer",
    Kind.DELIVERY: "carrier",
    Kind.RECEIPT: "carrier",
    Kind.MERCHANT: "merchant",
    Kind.INVOICE: "issuer",
    Kind.REUSE: "approved_aggregate",
}


def require_aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A timestamp must include its UTC offset")


@dataclass(frozen=True, slots=True)
class Observation:
    case_id: str
    ref: str
    kind: Kind
    source: str
    occurred: datetime
    recorded: datetime
    sequence: int
    value: str
    amount_minor: int | None = None
    parent: str | None = None
    currency: str = "INR"

    def __post_init__(self):
        require_aware(self.occurred)
        require_aware(self.recorded)
        if not self.ref or not self.case_id or not self.value or self.sequence < 1:
            raise ValueError("Incomplete observation")
        if not isinstance(self.kind, Kind):
            raise ValueError("Unsupported event type")
        if self.kind in (Kind.CAPTURE, Kind.REFUND):
            if type(self.amount_minor) is not int or self.amount_minor <= 0:
                raise ValueError("Expected positive integer minor units")
        elif self.amount_minor is not None:
            raise ValueError("Only ledger postings carry money")


@dataclass(frozen=True, slots=True)
class Snapshot:
    case_id: str
    cutoff: datetime
    watermark: int
    records: tuple[Observation, ...]

    def of(self, kind: Kind) -> tuple[Observation, ...]:
        return tuple(row for row in self.records if row.kind == kind)


@dataclass(frozen=True, slots=True)
class Balance:
    captured_minor: int
    refunded_minor: int
    unrefunded_minor: int
    citations: tuple[str, ...]
    currency: str = "INR"


class IncompleteLedger(ValueError):
    """Known records do not justify a definitive amount."""


def reconcile(view: Snapshot) -> Balance:
    """Maintain the single-payment packet contract using the general ledger."""
    from .events import opening_postings
    from .ledger import report
    from .temporal import Grant

    coverage = view.of(Kind.COVERAGE)
    captures = view.of(Kind.CAPTURE)
    if not captures or not coverage or coverage[-1].occurred != view.cutoff:
        raise IncompleteLedger("complete_payment_and_refund_history")
    if any(r.value != "complete" for r in coverage if r.occurred == view.cutoff):
        raise IncompleteLedger("complete_payment_and_refund_history")
    entries = opening_postings(view.records)
    result = report(entries, Grant("reviewer", view.case_id), view.cutoff, view.watermark)
    if result["issues"]:
        reason = result["issues"][0]["reason"]
        raise IncompleteLedger(
            {
                "coverage_required": "complete_payment_and_refund_history",
                "invalid_parent_time": "unmatched_refund",
            }.get(reason, reason)
        )
    if len({e.value for e in captures}) != 1 or len(result["legs"]) != 1:
        raise IncompleteLedger("ambiguous_capture")
    totals = result["legs"][0]
    refs = tuple(ref for _, _, ref in totals["citations"]) + (coverage[-1].ref,)
    return Balance(totals["captured"], totals["refunded"], totals["unrefunded"], refs)
