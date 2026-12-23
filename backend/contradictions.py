"""Compare approved, normalized statements. Findings concern claims, never intent."""

import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import InvalidOperation
from enum import StrEnum
from itertools import combinations, product

from .documents import authorized
from .domain import require_aware
from .events import SCALE, Rate
from .runtime import digest


class State(StrEnum):
    CONFIRMED = "confirmed_contradiction"
    POSSIBLE = "potential_contradiction"
    EXPLAINED = "explained_discrepancy"
    MISSING = "insufficient_evidence"
    QUALITY = "data_quality_issue"


@dataclass(frozen=True)
class Scope:
    case: str
    subject: str
    order: str = ""
    line: str = ""
    leg: str = ""
    quantity: int = 1
    unit: str = "item"
    role: str = ""

    def __post_init__(self):
        if not self.case or not self.subject or self.quantity < 1:
            raise ValueError("missing comparison scope")


@dataclass(frozen=True)
class Statement:
    scope: Scope
    kind: str
    value: str | int | tuple
    ref: str
    source: str
    at: datetime
    recorded: datetime
    sequence: int
    version: int = 1
    quote: str = ""
    currency: str = ""
    basis: str = ""
    certain: bool = True
    verified: bool = True
    complete: bool = True
    accuracy_m: float = 0
    corrects: str = ""
    anchor: tuple = ()

    # Corrections target a prior citation from the same speaker.
    @property
    def citation(self):
        return f"{self.source}/{self.ref}@{self.version}"

    def __post_init__(self):
        require_aware(self.at)
        require_aware(self.recorded)
        if not all((self.kind, self.ref, self.source)) or min(self.sequence, self.version) < 1:
            raise ValueError("missing attribution")
        if self.accuracy_m < 0 or not math.isfinite(self.accuracy_m):
            raise ValueError("invalid precision")
        if self.kind in {"destination", "location"} and isinstance(self.value, tuple):
            if len(self.value) != 2 or not (
                -90 <= self.value[0] <= 90 and -180 <= self.value[1] <= 180
            ):
                raise ValueError("invalid coordinates")
        if self.kind in {"amount", "fee"} and (
            type(self.value) is not int or self.currency not in SCALE
        ):
            raise ValueError("money requires currency and minor units")

    def excerpt(self):
        return {
            "citation": self.citation,
            "speaker": self.source,
            "quote": self.quote,
            "kind": self.kind,
            "value": self.value,
            "at": self.at.isoformat(),
            "recorded": self.recorded.isoformat(),
            "anchor": self.anchor,
            "currency": self.currency,
            "basis": self.basis,
            "certain": self.certain,
            "verified": self.verified,
            "complete": self.complete,
        }


def merge(findings):
    """Stable results across different agent and evidence ordering."""
    unique = {}
    for finding in findings:
        key = finding["id"]
        if key in unique:
            if unique[key]["revision"] != finding["revision"]:
                raise ValueError("conflicting assessments need review")
            continue
        unique[key] = finding
    return [unique[k] for k in sorted(unique)]


def distance_m(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 12742000 * math.asin(math.sqrt(min(1, h)))


TRANSITIONS = {
    "pending": {"settled", "failed", "cancelled"},
    "authorized": {"captured", "settled", "voided"},
    "captured": {"settled"},
    "settled": {"reversed", "refunded"},
    "not_shipped": {"shipped", "delivered"},
    "shipped": {"delivered", "returned"},
    "delivered": {"returned"},
}
EXCLUSIVE = [
    {"settled", "failed", "cancelled", "pending"},
    {"delivered", "not_delivered"},
    {"shipped", "not_shipped", "never_shipped"},
    {"received", "not_received"},
]


class Comparison:
    """Search the entire aligned group for counterevidence independently of top K."""

    def __init__(self, scope, rows, tolerance):
        self.scope = scope
        self.rows = sorted(
            rows, key=lambda a: (a.at, a.recorded, a.sequence, a.citation, a.kind, str(a.value))
        )
        self.tolerance = tolerance
        self.facts = defaultdict(list)
        self.results = []
        self.support = set()

    def add(self, predicate, state, reason, sides, request="", proofs=(), searched=()):
        sides = sorted(sides, key=lambda a: (a.at, a.citation, a.kind, str(a.value)))
        if any(not a.certain for a in sides):
            state, reason, request = State.QUALITY, "unreliable_extraction", "readable_original"
        elif state in (State.CONFIRMED, State.EXPLAINED) and not all(a.verified for a in sides):
            state, reason, request = State.POSSIBLE, "unconfirmed_scope", "verify_scope"
        sources = sorted({a.citation for a in sides})
        times = sorted({a.at.isoformat() for a in sides})
        key = digest([asdict(self.scope), predicate, times, sources])
        # Include the evidence consulted even when it did not establish an explanation.
        consulted = sorted({r.citation for kind in searched for r in self.facts[kind]})
        item = {
            "id": key,
            "scope": asdict(self.scope),
            "predicate": predicate,
            "state": state,
            "reason": reason,
            "sources": sources,
            "sides": [a.excerpt() for a in sides],
            "request": request,
            "searched": list(searched),
            "considered": consulted,
            "explanation": [a.excerpt() for a in proofs],
            "escalate": state in (State.CONFIRMED, State.POSSIBLE),
        }
        item["revision"] = digest(item)
        self.results.append(item)

    def proof(self, kinds, value=None, before=None):
        return next(
            (
                x
                for kind in kinds
                for x in self.facts[kind]
                if x.verified
                and x.certain
                and x.complete
                and (value is None or x.value == value)
                and (before is None or x.at <= before)
            ),
            None,
        )

    def preprocess(self):
        superseded = set()
        known = {}
        for row in sorted(self.rows, key=lambda a: (a.recorded, a.sequence)):
            if row.corrects:
                old = known.get((row.corrects, row.kind))
                if (
                    old
                    and old.source == row.source
                    and old not in superseded
                    and row.verified
                    and row.certain
                ):
                    superseded.add(old)
                    self.add("correction", State.EXPLAINED, "superseded", [old, row])
                else:
                    self.add(
                        "correction",
                        State.QUALITY,
                        "invalid_supersession",
                        [row],
                        "verify_revision",
                    )
            known[row.citation, row.kind] = row
        for row in self.rows:
            if row not in superseded:
                self.facts[row.kind].append(row)

    def monetary(self, a, b):
        sides = [a, b]
        lookup = ("rate", "fee", "amount", "correction")
        if not (a.complete and b.complete):
            self.add(
                "amount",
                State.MISSING,
                "incomplete_ledger",
                sides,
                "complete_history",
                searched=lookup,
            )
        elif a.currency != b.currency:
            for rate in self.facts["rate"]:
                if not (rate.verified and rate.certain and rate.complete):
                    continue
                for src, dst in ((a, b), (b, a)):
                    if (rate.currency, rate.basis) != (
                        src.currency,
                        dst.currency,
                    ) or rate.at > src.at:
                        continue
                    conversion = Rate(dst.currency, str(rate.value), rate.ref, rate.at, "half_even")
                    try:
                        converted = conversion.convert(src.value, src.currency)
                    except (InvalidOperation, ValueError):
                        self.add(
                            "amount",
                            State.QUALITY,
                            "invalid_rate",
                            sides,
                            "documented_rate",
                            searched=lookup,
                        )
                        return
                    if converted == dst.value:
                        self.add(
                            "amount",
                            State.EXPLAINED,
                            "currency_conversion",
                            sides,
                            proofs=[rate],
                            searched=lookup,
                        )
                        return
            self.add(
                "amount", State.MISSING, "currency_basis", sides, "documented_rate", searched=lookup
            )
        elif a.basis != b.basis:
            by_basis = {r.basis: r.value for r in sides}
            if "gross" in by_basis and "net" in by_basis:
                difference = by_basis["gross"] - by_basis["net"]
                fee = next(
                    (
                        f
                        for f in self.facts["fee"]
                        if f.currency == a.currency
                        and f.value == difference
                        and f.value >= 0
                        and f.certain
                        and f.verified
                        and f.complete
                    ),
                    None,
                )
                if fee:
                    self.add(
                        "amount",
                        State.EXPLAINED,
                        "net_of_fees",
                        sides,
                        proofs=[fee],
                        searched=lookup,
                    )
                    return
            self.add(
                "amount", State.MISSING, "unmatched_basis", sides, "fee_breakdown", searched=lookup
            )
        elif a.value == b.value:
            self.support.update(r.citation for r in sides if r.certain)
        elif a.at != b.at:
            self.add(
                "amount",
                State.POSSIBLE,
                "different_periods",
                sides,
                "align_cutoffs",
                searched=lookup,
            )
        else:
            self.add(
                "amount",
                State.CONFIRMED,
                "exclusive_amounts",
                sides,
                "reconcile_posting",
                searched=lookup,
            )

    def status(self, a, b):
        if a.value == b.value:
            self.support.update(r.citation for r in (a, b) if r.certain)
            return
        sides = [a, b]
        lookup = ("status", "correction")
        if a.at < b.at and b.value in TRANSITIONS.get(a.value, set()):
            self.add("status", State.EXPLAINED, "valid_transition", sides, searched=lookup)
        elif any({a.value, b.value} <= group for group in EXCLUSIVE) and {a.value, b.value} != {
            "not_shipped",
            "never_shipped",
        }:
            if not (a.complete and b.complete):
                self.add(
                    "status",
                    State.MISSING,
                    "incomplete_history",
                    sides,
                    "later_events",
                    searched=lookup,
                )
            elif a.at != b.at:
                self.add(
                    "status",
                    State.POSSIBLE,
                    "unresolved_transition",
                    sides,
                    "later_events",
                    searched=lookup,
                )
            else:
                self.add(
                    "status",
                    State.CONFIRMED,
                    "exclusive_states",
                    sides,
                    "resolve_status",
                    searched=lookup,
                )

    def geography(self, a, b):
        if a.value == b.value:
            self.support.update((a.citation, b.citation))
            return
        lookup = ("gift", "redirect")
        proof = self.proof(lookup, b.value, b.at)
        if proof:
            self.add(
                "location",
                State.EXPLAINED,
                "authorized_destination",
                [a, b],
                proofs=[proof],
                searched=lookup,
            )
        elif (
            isinstance(a.value, tuple)
            and isinstance(b.value, tuple)
            and distance_m(a.value, b.value) <= a.accuracy_m + b.accuracy_m
        ):
            self.add("location", State.EXPLAINED, "within_accuracy", [a, b], searched=lookup)
        else:
            self.add(
                "location",
                State.POSSIBLE,
                "destination_mismatch",
                [a, b],
                "redirect_authorization",
                searched=lookup,
            )

    def run(self, require_delivery):
        self.preprocess()
        f = self.facts
        for a, b in combinations(f["amount"], 2):
            self.monetary(a, b)
        for a, b in combinations(f["status"], 2):
            self.status(a, b)
        for a, b in product(f["destination"], f["location"]):
            self.geography(a, b)
        for a, b in product(f["dispatch"], f["delivery"]):
            if b.at + self.tolerance < a.at:
                self.add(
                    "sequence",
                    State.CONFIRMED,
                    "delivery_before_dispatch",
                    [a, b],
                    "verify_tracking",
                    searched=("dispatch", "delivery", "correction"),
                )
            elif a.at <= b.at and b.recorded < a.recorded:
                self.add("sequence", State.EXPLAINED, "delayed_upload", [a, b])
            else:
                self.support.update([a.citation, b.citation])
        for a, b in product(f["refund"], f["complaint"]):
            if a.at < b.at:
                proof = self.proof(("goodwill",), a.value)
                self.add(
                    "timing",
                    State.EXPLAINED if proof else State.POSSIBLE,
                    "goodwill_credit" if proof else "preexisting_refund",
                    [a, b],
                    "" if proof else "refund_purpose",
                    [proof] if proof else [],
                    ("goodwill",),
                )
        for a, b in product(f["buyer"], f["invoice_owner"] + f["recipient"]):
            if a.value == b.value:
                self.support.update((a.citation, b.citation))
                continue
            lookup = ("authorized_recipient",) if b.kind == "recipient" else ("invoice_role",)
            proof = self.proof(lookup, b.value, b.at)
            self.add(
                "identity",
                State.EXPLAINED if proof else State.POSSIBLE,
                "verified_role" if proof else "role_mismatch",
                [a, b],
                "" if proof else "verify_role",
                [proof] if proof else [],
                lookup,
            )
        for kind in ("serial", "originator"):
            for a, b in combinations(f[kind], 2):
                if a.value == b.value:
                    continue
                if kind == "originator":
                    self.add(
                        kind,
                        State.QUALITY,
                        "conflicting_provenance",
                        [a, b],
                        "original_source",
                        searched=("originator",),
                    )
                else:
                    self.add(
                        kind,
                        State.CONFIRMED,
                        "serial_mismatch",
                        [a, b],
                        "verify_serial",
                        searched=("serial", "correction"),
                    )
        for r in f["reuse"]:
            proof = self.proof(("basket",), r.value)
            self.add(
                "reuse",
                State.EXPLAINED if proof else State.POSSIBLE,
                "same_basket" if proof else "verify_reuse",
                [r],
                "" if proof else "issuer_confirmation",
                [proof] if proof else [],
                ("basket",),
            )
        for a, b in combinations(f["instrument"], 2):
            if a.value == b.value and a.source != b.source:
                proof = self.proof(("household",), a.value)
                if proof:
                    self.add(
                        "instrument",
                        State.EXPLAINED,
                        "shared_household",
                        [a, b],
                        proofs=[proof],
                        searched=("household",),
                    )
        for a, b in combinations(f["notice"], 2):
            if a.value == b.value:
                self.add("notice", State.EXPLAINED, "same_posting", [a, b])
        if require_delivery and not any(
            r.certain
            and r.verified
            and r.complete
            and r.value in ("verified", "verified_receipt", "signed_receipt", "delivered")
            for r in f["delivery"]
        ):
            self.add(
                "delivery",
                State.MISSING,
                "confirmation_absent",
                f["dispatch"][:1],
                "delivery_confirmation",
                searched=("delivery",),
            )
        return self.results


def detect(statements, grant, cutoff, mark, *, required=(), tolerance=timedelta(), previous=None):
    authorized(grant, grant.case_id)
    require_aware(cutoff)
    if mark < 0 or tolerance < timedelta():
        raise ValueError("invalid bounds")
    required = tuple(required)
    groups = defaultdict(list)
    for row in statements:
        if (
            row.scope.case != grant.case_id
            or row.at > cutoff
            or row.recorded > cutoff
            or row.sequence > mark
        ):
            continue
        if row.kind == "reuse" and not grant.allow_overlap:
            continue
        groups[row.scope].append(row)
    for scope in required:
        authorized(grant, scope.case)
        groups.setdefault(scope, [])
    findings = []
    support = set()
    for scope, rows in groups.items():
        comparison = Comparison(scope, set(rows), tolerance)
        findings.extend(comparison.run(scope in required))
        support.update(comparison.support)
    findings = merge(findings)
    revised = []
    if previous:
        if (
            previous["case"] != grant.case_id
            or previous["grant"] != digest(asdict(grant))
            or datetime.fromisoformat(previous["cutoff"]) > cutoff
            or previous["mark"] > mark
        ):
            raise PermissionError("incompatible history")
        old = {f["id"]: f for f in previous["findings"]}
        for f in findings:
            prior = old.get(f["id"])
            if prior and prior["revision"] != f["revision"]:
                revised.append(
                    {
                        "previous": prior["revision"],
                        "current": f["revision"],
                        "resolved": f["state"] == State.EXPLAINED,
                    }
                )
    return {
        "case": grant.case_id,
        "cutoff": cutoff.isoformat(),
        "mark": mark,
        "grant": digest(asdict(grant)),
        "findings": findings,
        "support": sorted(support),
        "revisions": revised,
        "requests": sorted({r["request"] for r in findings if r["request"]}),
        "escalate": any(f["escalate"] for f in findings),
    }


def check_draft(decision, topic, proposal):
    """Review a draft against a resolved constraint, withholding on missing applicability."""
    required = decision["requirements"].get(topic)
    refs = [key for key in decision["applied"] if decision["clauses"][key]["topic"] == topic]
    if decision["status"] != "resolved" or not required:
        return {
            "blocked": True,
            "state": State.MISSING,
            "requests": decision["requests"] or ["applicable_policy"],
            "citations": [],
        }
    conflict = required != proposal
    return {
        "blocked": conflict,
        "state": State.CONFIRMED if conflict else None,
        "proposal": proposal,
        "required": required,
        "citations": refs,
        "line": decision["line"],
    }
