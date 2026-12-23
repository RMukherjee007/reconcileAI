"""Pure transition contracts for a single in-order economic history.

The input position is the source's causal sequence, never network arrival order.
Amounts on capture settlements are portions. Other requests carry their face value.
"""

from dataclasses import dataclass, replace
from enum import StrEnum


class Object(StrEnum):
    AUTH = "authorization"
    CAPTURE = "capture"
    CAPTURE_REVERSAL = "capture_reversal"
    REFUND = "refund"
    REFUND_REVERSAL = "refund_reversal"
    CHARGEBACK = "chargeback"
    DISPUTE = "dispute"


REVERSAL = {"": ("pending",), "pending": ("settled", "failed")}
TRANSITIONS: dict[Object, dict[str, tuple[str, ...]]] = {
    Object.AUTH: {
        "": ("created",),
        "created": ("authorized", "failed"),
        "authorized": ("partial", "consumed", "expired", "voided"),
        "partial": ("partial", "consumed", "expired", "voided"),
    },
    Object.CAPTURE: {
        "": ("created",),
        "created": ("captured", "failed"),
        "captured": ("partial", "settled", "voided"),
        "partial": ("partial", "settled", "voided"),
    },
    Object.CAPTURE_REVERSAL: REVERSAL,
    Object.REFUND: {
        "": ("requested",),
        "requested": ("pending", "cancelled"),
        "pending": ("settled", "failed"),
    },
    Object.REFUND_REVERSAL: REVERSAL,
    Object.CHARGEBACK: {
        "": ("open",),
        "open": ("under_review",),
        "under_review": ("won", "lost", "withdrawn"),
    },
    Object.DISPUTE: {
        "": ("open",),
        "open": ("investigating",),
        "investigating": ("awaiting_evidence", "human_review"),
        "awaiting_evidence": ("investigating",),
        "human_review": ("closed", "awaiting_evidence"),
    },
}

PARENTS = {
    Object.CAPTURE: Object.AUTH,
    Object.CAPTURE_REVERSAL: Object.CAPTURE,
    Object.REFUND: Object.CAPTURE,
    Object.REFUND_REVERSAL: Object.REFUND,
    Object.CHARGEBACK: Object.CAPTURE,
}


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    position: int
    item: str
    kind: Object
    state: str
    amount: int = 0
    parent: str | None = None


@dataclass(frozen=True, slots=True)
class Entry:
    kind: Object
    state: str
    amount: int
    parent: str | None
    booked: int = 0
    used: int = 0


class MissingHistory(ValueError):
    """An incomplete sequence cannot establish a balance."""


def _post(book: dict[str, Entry], event: Event) -> None:
    kind, state = event.kind, event.state
    old = book.get(event.item)
    prior = old.state if old else ""
    if state not in TRANSITIONS[kind].get(prior, ()):
        raise ValueError(f"Invalid {kind} transition {prior!r} -> {state!r}")
    if old and (old.kind != kind or old.parent != event.parent):
        raise ValueError("Changed economic object")
    if kind in PARENTS:
        if event.parent not in book:
            raise MissingHistory("Unlinked parent")
        parent = book[event.parent]
        if parent.kind != PARENTS[kind]:
            raise ValueError("Incorrect parent type")
    elif event.parent is not None:
        raise ValueError("Unexpected parent")

    entry = replace(old, state=state) if old else Entry(kind, state, event.amount, event.parent)
    portion = kind == Object.CAPTURE and state in ("partial", "settled")
    if type(event.amount) is not int or event.amount < 0:
        raise ValueError("Invalid minor units")
    if (kind == Object.DISPUTE) != (event.amount == 0):
        raise ValueError("Only disputes are nonmonetary")
    if not portion and event.amount != entry.amount:
        raise ValueError("Changed face amount")

    if kind == Object.AUTH and state in ("partial", "consumed"):
        raise ValueError("Authorization usage is derived from captures")
    if kind == Object.CAPTURE and state == "captured":
        used = parent.used + entry.amount
        if parent.state not in ("authorized", "partial") or used > parent.amount:
            raise ValueError("Insufficient authorization")
        book[event.parent] = replace(
            parent, used=used, state="consumed" if used == parent.amount else "partial"
        )
    if portion:
        total = entry.booked + event.amount
        if total > entry.amount or (state == "settled") != (total == entry.amount):
            raise ValueError("Invalid settlement allocation")
        entry = replace(entry, booked=total)
    if kind in (Object.REFUND, Object.CAPTURE_REVERSAL, Object.REFUND_REVERSAL, Object.CHARGEBACK):
        if not old and entry.amount > parent.booked:
            raise ValueError("Missing settled principal")
        if state == "settled":
            if parent.used + entry.amount > parent.booked:
                raise ValueError("Overlapping credits or excess reversal")
            book[event.parent] = replace(parent, used=parent.used + entry.amount)
            entry = replace(entry, booked=entry.amount)
            if kind == Object.REFUND_REVERSAL:
                capture = book[parent.parent]
                book[parent.parent] = replace(capture, used=capture.used - entry.amount)
    book[event.item] = entry


def replay(events: list[Event]) -> dict[str, Entry]:
    unique = {}
    for event in events:
        if (
            not event.item
            or not event.event_id
            or not isinstance(event.kind, Object)
            or type(event.position) is not int
            or event.position < 1
        ):
            raise ValueError("Invalid event envelope")
        if unique.setdefault(event.event_id, event) != event:
            raise ValueError("Conflicting event ID")
    book = {}
    for position, event in enumerate(sorted(unique.values(), key=lambda e: e.position), 1):
        if position != event.position:
            raise MissingHistory("Gap or ambiguous source position")
        _post(book, event)
    return book
