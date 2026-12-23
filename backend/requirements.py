"""Synthetic V1. Only authoritative typed observations satisfy these requirements."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from .domain import Kind, Snapshot


class Need(StrEnum):
    REQUIRED = "required"
    DELIVERY = "delivery_claim"
    CLARIFICATION = "clarification"
    OPTIONAL = "optional"


@dataclass(frozen=True)
class Requirement:
    kind: Kind
    need: Need
    request: str


@dataclass(frozen=True)
class Policy:
    version: str
    effective: datetime
    category: str
    requirements: tuple[Requirement, ...]

    def missing(self, view: Snapshot, need: Need) -> list[str]:
        return list(
            dict.fromkeys(
                rule.request
                for rule in self.requirements
                if rule.need == need and not view.of(rule.kind)
            )
        )


V1 = Policy(
    "IN-GOODS-V1",
    datetime(2026, 1, 1, tzinfo=UTC),
    "item_not_received",
    (
        Requirement(Kind.CAPTURE, Need.REQUIRED, "complete_payment_and_refund_history"),
        Requirement(Kind.COVERAGE, Need.REQUIRED, "complete_payment_and_refund_history"),
        Requirement(Kind.COMPLAINT, Need.REQUIRED, "customer_complaint"),
        Requirement(Kind.ORDER, Need.REQUIRED, "order_details"),
        Requirement(Kind.DELIVERY, Need.DELIVERY, "delivery_evidence"),
        Requirement(Kind.RECEIPT, Need.DELIVERY, "recipient_proof"),
        Requirement(Kind.MERCHANT, Need.CLARIFICATION, "merchant_response"),
        Requirement(Kind.REUSE, Need.OPTIONAL, ""),
    ),
)
