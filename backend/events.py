"""Canonical case events. Financial keys identify economic objects within a case.

The event reference is local to a processor account. A revision is a new receipt,
whereas a reversal is a separate economic object with an explicit parent.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext

from .domain import Kind, require_aware

SCALE = {"INR": 2, "USD": 2, "EUR": 2, "GBP": 2, "JPY": 0, "KRW": 0, "KWD": 3}
ROUNDING = {"half_even": ROUND_HALF_EVEN, "half_up": ROUND_HALF_UP}
MONEY = {
    "authorization",
    "capture_notice",
    "capture",
    "settlement",
    "refund",
    "refund_reversal",
    "capture_reversal",
    "chargeback",
    "fee",
}
CONTEXT = {
    "coverage",
    "promotion",
    "dispute",
    "close",
    "reopen",
    "mandate",
    "renewal",
    "cancel",
    "shipment",
    "replacement",
    "return",
    "order",
    "document",
    "delivery",
    "policy",
    "relationship",
    "scheduled",
    "transfer",
    "scan",
    "complaint",
    "evidence",
}


@dataclass(frozen=True, slots=True)
class Part:
    line: str
    amount: int
    quantity: int = 1


def split(amount: int, lines: list[str]) -> tuple[Part, ...]:
    """Equal allocation with deterministic remainder irrespective of input order."""
    if type(amount) is not int or amount < 0 or not lines or len(set(lines)) != len(lines):
        raise ValueError("invalid_split")
    share, extra = divmod(amount, len(lines))
    return tuple(Part(line, share + int(i < extra)) for i, line in enumerate(sorted(lines)))


def display(amount: int, currency: str) -> str:
    places = SCALE[currency]
    return f"{currency} {Decimal(amount).scaleb(-places):.{places}f}"


@dataclass(frozen=True, slots=True)
class Rate:
    target: str
    value: str  # target major units per source major unit
    source: str
    effective: datetime
    rounding: str

    def convert(self, amount: int, currency: str) -> int:
        require_aware(self.effective)
        if not self.source or self.rounding not in ROUNDING or self.target not in SCALE:
            raise ValueError("invalid_conversion")
        if not isinstance(self.value, str) or len(self.value) > 36:
            raise ValueError("invalid_rate")
        rate = Decimal(self.value)
        if not rate.is_finite() or rate <= 0 or abs(rate.adjusted()) > 12:
            raise ValueError("invalid_rate")
        with localcontext() as ctx:
            ctx.prec = 80
            result = (amount * rate).scaleb(SCALE[self.target] - SCALE[currency])
            return int(result.to_integral_value(rounding=ROUNDING[self.rounding]))


@dataclass(frozen=True, slots=True)
class Fact:
    case_id: str
    ref: str
    kind: str
    key: str
    occurred: str | None
    recorded: datetime  # trusted intake clock, even for rejected records
    sequence: int
    source: str = "ledger"
    account: str = "main"
    parent: str | None = None
    amount: int = 0
    currency: str = "INR"
    leg: str = "card"
    parts: tuple[Part, ...] = ()
    state: str = ""
    reason: str = ""
    request: str = ""
    previous: str | None = None
    withdrawn: bool = False
    trusted_recording: bool = True
    zone: str | None = None
    precision: str = "instant"
    position: int | None = None
    rate: Rate | None = None
    line: str = ""
    quantity: int = 1

    def __post_init__(self):
        require_aware(self.recorded)
        if not all(
            (self.case_id, self.source, self.account, self.ref, self.kind, self.key, self.leg)
        ):
            raise ValueError("missing_identity")
        if type(self.sequence) is not int or self.sequence < 1:
            raise ValueError("invalid_sequence")

    @property
    def identity(self):
        return self.source, self.account, self.ref

    def invalid(self):
        if self.position is not None and (type(self.position) is not int or self.position < 1):
            return "invalid_source_sequence"
        if self.kind not in MONEY | CONTEXT:
            return "unknown_event"
        if type(self.amount) is not int or self.amount < 0 or self.amount > 2**63 - 1:
            return "invalid_amount"
        if self.kind in MONEY and not self.amount:
            return "zero_posting"
        if self.kind not in MONEY and self.amount:
            return "unexpected_amount"
        if self.currency not in SCALE:
            return "unknown_currency"
        if type(self.quantity) is not int or not 1 <= self.quantity <= 2147483647:
            return "invalid_quantity"
        if self.parts and (
            len(set(p.line for p in self.parts)) != len(self.parts)
            or any(
                not p.line
                or type(p.amount) is not int
                or p.amount < 0
                or type(p.quantity) is not int
                or not 1 <= p.quantity <= 2147483647
                for p in self.parts
            )
            or sum(p.amount for p in self.parts) != self.amount
        ):
            return "allocation_mismatch"
        return None

    def payload(self):
        data = asdict(self)
        data.pop("sequence")
        data["recorded"] = self.recorded.isoformat()
        if self.rate:
            data["rate"]["effective"] = self.rate.effective.isoformat()
        return data

    @classmethod
    def decode(cls, payload, sequence):
        data = dict(payload)
        data["recorded"] = datetime.fromisoformat(data["recorded"])
        data["parts"] = tuple(Part(**p) for p in data["parts"])
        if data.get("rate"):
            rate = dict(data["rate"])
            rate["effective"] = datetime.fromisoformat(rate["effective"])
            data["rate"] = Rate(**rate)
        return cls(**data, sequence=sequence)


def opening_postings(records):
    """Normalize the original simulator settlement feed without inventing transitions."""
    kinds = {Kind.CAPTURE: "capture", Kind.REFUND: "refund", Kind.COVERAGE: "coverage"}
    return [
        Fact(
            r.case_id,
            r.ref,
            kinds[r.kind],
            r.value,
            r.occurred.isoformat(),
            r.recorded,
            r.sequence,
            source=r.source,
            amount=r.amount_minor or 0,
            currency=r.currency,
            parent=r.parent,
            state=r.value if r.kind == Kind.COVERAGE else "",
        )
        for r in records
        if r.kind in kinds
    ]
