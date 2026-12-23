"""Deterministic, line-specific interpretation of the trusted synthetic clause library."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .domain import require_aware
from .history import localize
from .runtime import digest


@dataclass(frozen=True)
class Clause:
    key: str
    version: int
    text: str
    trigger: str
    start: datetime
    recorded: datetime
    topic: str
    effect: str
    end: datetime | None = None
    region: str = "IN"
    category: str = "item_not_received"
    product: str = "physical"
    currency: str = "INR"
    merchant: str = ""
    priority: int = 0
    overrides: str = ""
    proof: str = ""
    references: tuple[str, ...] = ()
    ambiguous: bool = False
    days: int | None = None
    zone: str = "UTC"
    inclusive: bool = True

    def __post_init__(self):
        require_aware(self.start)
        require_aware(self.recorded)
        if self.end:
            require_aware(self.end)
            if self.end <= self.start:
                raise ValueError("empty policy interval")
        if self.version < 1 or not all((self.key, self.text, self.topic, self.effect)):
            raise ValueError("invalid clause")
        if self.days is not None and self.days < 0:
            raise ValueError("invalid deadline")
        ZoneInfo(self.zone)

    @property
    def ref(self):
        return f"{self.key}@{self.version}"

    def payload(self):
        return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(self).items()}


@dataclass(frozen=True)
class Item:
    line: str
    purchase: datetime | None
    filing: datetime | None
    region: str
    region_ref: str
    category: str = "item_not_received"
    product: str = "physical"
    currency: str = "INR"
    merchant: str = ""
    contract_ref: str = ""
    # Reviewers supply (condition, confirmed or disproved, source) from this snapshot.
    proofs: tuple[tuple[str, bool, str], ...] = ()
    purchase_ref: str = ""
    filing_ref: str = ""


def deadline(clause, trigger, filing):
    """Add local calendar days, preserving the wall clock even across DST changes."""
    zone = ZoneInfo(clause.zone)
    wall = trigger.astimezone(zone).replace(tzinfo=None) + timedelta(days=clause.days)
    due = localize(wall, clause.zone)
    return {
        "due": due.astimezone(zone).isoformat(),
        "zone": clause.zone,
        "inclusive": clause.inclusive,
        "days": clause.days,
        "timely": None if filing is None else filing < due or (clause.inclusive and filing == due),
    }


def decide(library, item, cutoff):
    require_aware(cutoff)
    triggers = {"review": cutoff, "purchase": item.purchase, "filing": item.filing}
    for value in triggers.values():
        if value:
            require_aware(value)
    if not item.line:
        raise ValueError("missing order line")
    blocks = set()
    excluded = []
    applicable = defaultdict(list)
    deadlines = {}
    proofs = {}
    for name, answer, source in item.proofs:
        if not source or type(answer) is not bool or (name in proofs and proofs[name][0] != answer):
            blocks.add("verify_" + name)
        else:
            proofs[name] = (answer, source)
    if not item.region or not item.region_ref:
        blocks.add("region")
    if item.purchase and item.filing and item.filing < item.purchase:
        blocks.add("verify_event_order")
    for c in library:
        if not isinstance(c, Clause):
            raise TypeError("only trusted clauses are eligible")
        if c.recorded > cutoff:
            # No future identifier or contents in the historical response.
            continue
        reason = next(
            (
                field
                for field in ("region", "product", "category", "currency", "merchant")
                if getattr(c, field) and getattr(c, field) != getattr(item, field)
            ),
            None,
        )
        event = triggers.get(c.trigger)
        if not reason:
            if not event or event > cutoff:
                reason = "trigger"
                blocks.add("verify_" + c.trigger)
            elif event < c.start or (c.end and event >= c.end):
                reason = "effective_interval"
            elif c.merchant and not item.contract_ref:
                reason = "merchant_contract"
                blocks.add("merchant_contract")
        if reason:
            excluded.append({"ref": c.ref, "field": reason})
        else:
            applicable[c.key].append(c)
    cited = {}
    active = {}
    for key, variants in sorted(applicable.items()):
        if len(variants) != 1:
            blocks.add("overlapping_versions:" + key)
            continue
        c = variants[0]
        cited[c.ref] = c.payload()
        if c.ambiguous:
            blocks.add("interpret:" + c.ref)
        for other in (*c.references, *([c.overrides] if c.overrides else [])):
            if len(applicable.get(other, ())) != 1:
                blocks.add("linked_clause:" + other)
        if c.proof:
            if c.proof not in proofs:
                blocks.add("proof:" + c.proof)
                continue
            if not proofs[c.proof][0]:
                excluded.append({"ref": c.ref, "field": "condition_false"})
                continue
        active[key] = c

    overrides = {}
    for c in active.values():
        if not c.overrides:
            continue
        base = active.get(c.overrides)
        if not base or base.topic != c.topic or c.priority < base.priority:
            blocks.add("invalid_override:" + c.ref)
            continue
        chain = {c.key}
        current = base
        while current:
            if current.key in chain:
                blocks.add("cyclic_precedence")
                break
            chain.add(current.key)
            current = active.get(current.overrides)
        overrides.setdefault(base.ref, []).append(c.ref)
    groups = defaultdict(list)
    for c in active.values():
        if c.ref not in overrides:
            groups[c.topic].append(c)
    selected = []
    for topic, options in sorted(groups.items()):
        highest = max(c.priority for c in options)
        winners = [c for c in options if c.priority == highest]
        if (
            len(
                {
                    (
                        c.effect,
                        c.days,
                        c.trigger if c.days is not None else "",
                        c.zone if c.days is not None else "",
                        c.inclusive if c.days is not None else None,
                    )
                    for c in winners
                }
            )
            > 1
        ):
            blocks.add("conflict:" + topic)
            continue
        for c in options:
            if c not in winners:
                excluded.append({"ref": c.ref, "field": "priority"})
                continue
            selected.append(c)
            if c.days is not None:
                filing = item.filing
                if not filing or filing > cutoff:
                    blocks.add("verify_filing")
                    filing = None
                try:
                    deadlines[c.ref] = deadline(c, triggers[c.trigger], filing)
                except ValueError:
                    blocks.add("verify_deadline:" + c.ref)
    if not applicable or not active:
        blocks.add("applicable_policy")
    basis = {
        "region": item.region,
        "region_ref": item.region_ref,
        "product": item.product,
        "category": item.category,
        "currency": item.currency,
        "merchant": item.merchant,
        "contract_ref": item.contract_ref,
        "proofs": proofs,
        "purchase_ref": item.purchase_ref,
        "filing_ref": item.filing_ref,
        "triggers": {k: v.isoformat() for k, v in triggers.items() if v and v <= cutoff},
    }
    result = {
        "line": item.line,
        "basis": basis,
        "status": "unresolved" if blocks else "resolved",
        "requests": sorted(blocks),
        "clauses": cited,
        "overrides": overrides,
        "excluded": excluded,
        "deadlines": deadlines,
        "applied": [] if blocks else [c.ref for c in selected],
        "requirements": {} if blocks else {c.topic: c.effect for c in selected},
    }
    result["version"] = digest(result)
    return result


def resolve(library, items, cutoff):
    clauses = tuple(library)
    result = {}
    for item in items:
        if item.line in result:
            raise ValueError("duplicate line")
        result[item.line] = decide(clauses, item, cutoff)
    return result


def rank(decision, query, model):
    """Semantic relevance changes display order only. Preserve linked clauses in the decision."""
    refs = decision["applied"]
    if not refs:
        return []
    query_vector, *vectors = model.encode([query, *[decision["clauses"][k]["text"] for k in refs]])
    costs = [
        (key, sum(x * y for x, y in zip(query_vector, v, strict=True)))
        for key, v in zip(refs, vectors, strict=True)
    ]
    return sorted(costs, key=lambda pair: (-pair[1], pair[0]))


# Authored synthetic data, independent of uploaded attachments and evaluator labels.
JAN = datetime(2026, 1, 1, tzinfo=UTC)
JUL = datetime(2026, 7, 1, tzinfo=UTC)
LIBRARY = (
    Clause(
        "receipt",
        1,
        "Require destination and recipient proof before confirming delivery.",
        "purchase",
        JAN,
        JAN,
        "delivery",
        "verified_recipient",
        end=JUL,
        references=("redirect",),
    ),
    Clause(
        "receipt",
        2,
        "Require signed receipt and destination verification.",
        "purchase",
        JUL,
        JUL,
        "delivery",
        "signed_receipt",
        references=("redirect",),
    ),
    Clause(
        "redirect",
        1,
        "Exclude unverified address changes from delivery proof.",
        "purchase",
        JAN,
        JAN,
        "redirect",
        "authorization_required",
    ),
    Clause(
        "filing",
        1,
        "File within 30 local calendar days of purchase including the deadline.",
        "purchase",
        JAN,
        JAN,
        "window",
        "timely_filing",
        days=30,
        zone="Asia/Kolkata",
    ),
    Clause(
        "review",
        1,
        "Escalate the dispute to a human before any refund decision.",
        "filing",
        JAN,
        JAN,
        "recommendation",
        "human_review",
    ),
    Clause(
        "gift",
        1,
        "For a verified gift accept the authorized recipient's receipt at the approved destination.",
        "purchase",
        JAN,
        JAN,
        "delivery",
        "authorized_recipient",
        overrides="receipt",
        priority=1,
        proof="gift_instruction",
    ),
    Clause(
        "digital",
        1,
        "Digital delivery requires download confirmation.",
        "purchase",
        JAN,
        JAN,
        "delivery",
        "download_receipt",
        product="digital",
    ),
    Clause(
        "return",
        1,
        "File a return within 14 calendar days of purchase.",
        "purchase",
        JAN,
        JAN,
        "window",
        "timely_filing",
        days=14,
        category="return",
        zone="Asia/Kolkata",
    ),
)
