"""Hand-calculated MIX-02 example, in paise."""

from backend.events import Fact
from backend.ledger import report
from backend.temporal import Grant

from .reference import jan


def mixed():
    case = "C-phone-02"

    def row(day, ref, kind, amount, parent=None, state=""):
        return Fact(
            case,
            ref,
            kind,
            ref,
            jan(day).isoformat(),
            jan(day),
            day,
            amount=amount,
            parent=parent,
            state=state,
            line="phone",
        )

    return [
        row(1, "P", "capture", 4_500_000),
        row(2, "R", "refund", 1_000_000, "P"),
        row(3, "R2", "refund", 500_000, "P"),
        row(4, "V", "refund_reversal", 500_000, "R2"),
        row(5, "R3", "refund", 1_500_000, "P", "pending"),
        row(6, "CB", "chargeback", 2_000_000, "P", "open"),
        row(8, "H", "coverage", 0, state="complete"),
    ]


def mixed_packet():
    events = mixed()
    return report(events, Grant("reviewer", events[0].case_id), jan(8), 8)
