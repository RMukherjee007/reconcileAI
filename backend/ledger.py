"""Read-only ledger over a single approved case. Amounts stay in minor units."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime
from decimal import DecimalException

from .events import MONEY
from .history import History, history
from .lifecycle import TRANSITIONS, Object
from .temporal import Grant

OPENING = {
    "authorization": {"authorized", "expired", "voided", "failed"},
    "capture": {"settled", "voided", "failed"},
    "settlement": {"settled"},
    "capture_notice": {"captured", "voided", "failed"},
    "refund": {"requested", "pending", "settled", "cancelled", "failed"},
    "refund_reversal": {"pending", "settled", "failed"},
    "capture_reversal": {"pending", "settled", "failed"},
    "chargeback": {"open", "under_review", "won", "lost", "withdrawn", "credited"},
    "fee": {"settled"},
}
DEFAULT = {"authorization": "authorized", "chargeback": "open", "capture_notice": "captured"}


def state(e):
    return e.state or DEFAULT.get(e.kind, "settled")


def bucket(e):
    return (e.leg, e.currency)


def distribution(e):
    return {p.line: p.amount for p in e.parts} if e.parts else {e.line or "_order": e.amount}


def economic_signature(e):
    return (e.kind, e.parent, e.amount, e.currency, e.leg, e.parts, e.line, e.rate)


def advance(old, new):
    """Permit attested opening states and subsequent transitions, not terminal rewrites."""
    if economic_signature(old) != economic_signature(new):
        return False
    prior, current = state(old), state(new)
    if prior == current:
        return True
    if new.kind == "chargeback" and prior == "lost" and current == "credited":
        return True
    if new.kind == "capture_notice":
        return prior == "captured" and current == "voided"
    if new.kind in ("fee", "settlement", "capture"):
        return False
    return current in TRANSITIONS[Object(new.kind)].get(prior, ())


class Ledger:
    def __init__(self, view: History):
        self.view = view
        # Filter by recording time first, then reconstruct the business chronology.
        # Explicit source ordering resolves equal instants for the same object.
        self.records = sorted(
            view.active,
            key=lambda e: (
                view.intervals[e.identity].start if view.intervals[e.identity] else e.recorded,
                e.position if e.position is not None else 0,
                e.recorded,
                e.sequence,
                e.identity,
            ),
        )
        self.issues = []
        self.blocked = False
        self.totals = defaultdict(Counter)
        self.lines = defaultdict(Counter)
        self.citations = defaultdict(list)
        self.remaining = {}
        self.entries = {}
        self.openings = {}
        self.unmatched = []
        self.accounts = {}
        self.fx = []
        self.requests = {}
        self.disputes = []
        self.returns = []
        self.replacements = []

    def issue(self, code, e=None, *, block=True, **details):
        self.blocked |= block
        self.issues.append({"reason": code, "at": e.identity if e else None, **details})

    def unmatched_event(self, e, reason):
        self.issue(reason, e)
        self.unmatched.append(
            {
                "ref": e.identity,
                "amount": e.amount,
                "currency": e.currency,
                "parent": e.parent,
                "leg": e.leg,
            }
        )

    def identify(self):
        # The economic key is shared across reconciled processor reports. Distinct
        # notification references corroborate one posting, never multiply it.
        for e in self.records:
            if e.kind not in MONEY:
                continue
            if e.source not in ("ledger", "processor"):
                self.issue("unauthorized_posting", e)
                if any(r.source == "ledger" and r.key == e.key for r in self.records):
                    self.issue("processor_disagreement", e)
                continue
            self.openings.setdefault(e.key, e)
            if state(e) not in OPENING[e.kind]:
                self.issue("unknown_state", e)
                continue
            if e.kind == "refund" and e.request:
                request = (*e.identity[:2], e.request)
                other = self.requests.setdefault(request, e)
                if economic_signature(other) != economic_signature(e):
                    self.issue("request_collision", e)
                    continue
                if other.key != e.key:
                    if state(e) != state(other):
                        self.issue("request_linkage_required", e)
                    continue
            old = self.entries.get(e.key)
            if old:
                if old.identity[:2] != e.identity[:2] and (
                    state(old) != state(e) or economic_signature(old) != economic_signature(e)
                ):
                    self.issue("processor_disagreement", e, other=old.identity)
                    continue
                if not advance(old, e):
                    self.issue(
                        "posting_collision" if state(old) == state(e) else "incompatible_state", e
                    )
                    continue
                if state(old) == state(e):
                    continue
            self.entries[e.key] = e

    def add(self, e, field, allocation=None):
        allocation = distribution(e) if allocation is None else allocation
        self.totals[bucket(e)][field] += sum(allocation.values())
        self.citations[bucket(e)].append(e.identity)
        for line, amount in allocation.items():
            self.lines[(*bucket(e), line)][field] += amount

    def captures(self):
        authorizations = {k: e for k, e in self.entries.items() if e.kind == "authorization"}
        used = Counter()
        notices = Counter()
        settled_lines = defaultdict(Counter)
        signatures = {}
        for e in self.entries.values():
            if e.kind not in ("capture", "settlement") or state(e) != "settled":
                continue
            original = e
            if e.kind == "settlement":
                parent = self.entries.get(e.parent)
                if (
                    not parent
                    or parent.kind != "capture_notice"
                    or state(parent) == "failed"
                    or bucket(parent) != bucket(e)
                ):
                    self.unmatched_event(e, "pending_capture_link")
                    continue
                if parent.state == "voided":
                    if (
                        self.view.order(e, parent) != "before"
                        or self.openings[parent.key].state == "voided"
                    ):
                        self.unmatched_event(e, "incompatible_state")
                        continue
                    parent = self.openings[parent.key]
                if self.view.order(e, parent) in ("uncertain", "tie"):
                    self.unmatched_event(e, "ambiguous_settlement_time")
                    continue
                if self.view.order(e, parent) == "before":
                    self.unmatched_event(e, "settlement_before_capture")
                    continue
                notices[parent.key] += e.amount
                if notices[parent.key] > parent.amount:
                    self.issue("excess_settlement", e)
                if not e.parts and not e.line and parent.amount == e.amount:
                    e = replace(e, parts=parent.parts, line=parent.line)
                elif not e.parts and not e.line and (parent.parts or parent.line):
                    if len(distribution(parent)) != 1:
                        self.unmatched_event(e, "line_allocation_required")
                        continue
                    e = replace(e, line=next(iter(distribution(parent))))
                if parent.parts or parent.line:
                    limits = distribution(parent)
                    for line, amount in distribution(e).items():
                        settled_lines[parent.key][line] += amount
                        if line not in limits or settled_lines[parent.key][line] > limits[line]:
                            self.issue("settlement_allocation_exceeded", e, line=line)
                e = replace(e, parent=parent.parent)
            if e.parent:
                auth = authorizations.get(e.parent)
                if not auth or bucket(auth) != bucket(e):
                    self.unmatched_event(original, "missing_authorization")
                    continue
                if state(auth) == "authorized" and self.view.order(e, auth) == "before":
                    self.issue("capture_before_authorization", e)
                if state(auth) == "failed" or (
                    state(auth) in {"expired", "voided"} and self.view.order(e, auth) != "before"
                ):
                    self.issue("inactive_authorization", e)
                used[auth.key] += e.amount
                if used[auth.key] > auth.amount:
                    self.issue("authorization_exceeded", e, excess=used[auth.key] - auth.amount)
            sig = (bucket(e), e.amount, tuple(sorted(distribution(e).items())))
            if sig in signatures and original.kind == "capture" and (e.line or e.parts):
                self.issue("possible_duplicate_charge", e, block=False, other=signatures[sig])
            signatures[sig] = e.identity
            self.remaining[e.key] = distribution(e)
            self.add(e, "captured")
        for key, auth in authorizations.items():
            self.totals[bucket(auth)]["captured"] += 0
            self.citations[bucket(auth)].append(auth.identity)
            self.accounts[key] = {
                "amount": auth.amount,
                "used": used[key],
                "currency": auth.currency,
                "unused": max(0, auth.amount - used[key]) if state(auth) == "authorized" else 0,
            }

    def linked(self, e, parent):
        if self.view.order(e, parent) == "before":
            self.unmatched_event(e, "invalid_parent_time")
            return None
        if e.leg != parent.leg:
            if not any(
                r.kind == "transfer"
                and r.parent == e.key
                and r.leg == parent.leg
                and r.state == "verified"
                for r in self.records
            ):
                self.unmatched_event(e, "transfer_link_required")
                return None
            e = replace(e, leg=parent.leg)
        if e.currency == parent.currency:
            return e
        if not e.rate or e.rate.target != parent.currency:
            self.unmatched_event(e, "conversion_required")
            return None
        try:
            converted = e.rate.convert(e.amount, e.currency)
            if e.rate.effective > e.recorded or converted <= 0 or converted > 2**63 - 1:
                raise ValueError("invalid_rate")
            parts = tuple(replace(p, amount=e.rate.convert(p.amount, e.currency)) for p in e.parts)
            if parts and sum(p.amount for p in parts) != converted:
                raise ValueError("rounding_allocation_required")
        except (DecimalException, ValueError):
            self.unmatched_event(e, "invalid_conversion")
            return None
        self.fx.append(
            {
                "ref": e.ref,
                "original": e.amount,
                "currency": e.currency,
                "converted": converted,
                **e.payload()["rate"],
            }
        )
        return replace(e, currency=parent.currency, amount=converted, parts=parts)

    def allocate(self, e, available):
        if not e.parts and not e.line:
            if len(available) == 1:
                return {next(iter(available)): e.amount}
            if e.amount == sum(available.values()):
                return dict(available)
            self.unmatched_event(e, "line_allocation_required")
            return None
        result = distribution(e)
        if result.keys() - available.keys():
            self.unmatched_event(e, "unknown_line")
            return None
        return result

    def credits(self):
        refunds = {}
        pending = []
        # Resolve reversals against their own refund before checking cumulative
        # net exposure. A reversed credit can legitimately be reissued.
        for e in self.entries.values():
            if e.kind != "refund" or state(e) in ("cancelled", "failed"):
                continue
            parent = self.entries.get(e.parent)
            if e.parent not in self.remaining:
                code = (
                    "incompatible_state"
                    if parent and state(parent) == "voided"
                    else "unmatched_refund"
                )
                self.unmatched_event(e, code)
                continue
            e = self.linked(e, parent)
            if not e:
                continue
            parts = self.allocate(e, self.remaining[e.parent])
            if parts is None:
                continue
            if state(e) != "settled":
                pending.append((e, parts))
                self.add(e, "pending" if state(e) == "pending" else "requested", parts)
                continue
            refunds[e.key] = (e, parts)
        for e in self.entries.values():
            if e.kind != "refund_reversal" or state(e) != "settled":
                continue
            if e.parent not in refunds:
                self.unmatched_event(e, "unmatched_refund_reversal")
                continue
            parent, available = refunds[e.parent]
            e = self.linked(e, parent)
            if not e:
                continue
            parts = self.allocate(e, available)
            if parts is None:
                continue
            if any(amount > available[line] for line, amount in parts.items()):
                self.unmatched_event(e, "excess_reversal")
                continue
            for line, amount in parts.items():
                available[line] -= amount
            self.add(e, "refund_reversed", parts)
        for e, parts in refunds.values():
            self.add(e, "refunded", parts)
            for line, amount in parts.items():
                self.remaining[e.parent][line] -= amount
                if self.remaining[e.parent][line] < 0:
                    self.issue(
                        "excess_refund", e, line=line, excess=-self.remaining[e.parent][line]
                    )
        for e in self.entries.values():
            if e.kind == "fee":
                self.add(e, "fees")
            elif e.kind == "capture_reversal" and state(e) == "settled":
                if e.parent not in self.remaining:
                    self.unmatched_event(e, "unmatched_capture_reversal")
                    continue
                e = self.linked(e, self.entries[e.parent])
                if not e:
                    continue
                parts = self.allocate(e, self.remaining[e.parent])
                if parts is None:
                    continue
                self.add(e, "capture_reversed", parts)
                for line, amount in parts.items():
                    self.remaining[e.parent][line] -= amount
                    if self.remaining[e.parent][line] < 0:
                        self.issue("incompatible_state", e, line=line)
        exposure = Counter()
        for e, parts in pending:
            for line, n in parts.items():
                exposure[e.parent, line] += n
                if exposure[e.parent, line] > self.remaining[e.parent].get(line, 0):
                    self.issue("pending_exceeds_available", e, block=False)
        for e in self.entries.values():
            if e.kind != "chargeback" or state(e) in ("won", "withdrawn"):
                continue
            if e.parent not in self.remaining:
                self.unmatched_event(e, "unmatched_chargeback")
                continue
            e = self.linked(e, self.entries[e.parent])
            if not e:
                continue
            field = (
                "final_credit"
                if state(e) == "credited"
                else "lost_exposure"
                if state(e) == "lost"
                else "open_chargeback"
            )
            parts = distribution(e)
            if not e.parts and not e.line and len(self.remaining[e.parent]) == 1:
                parts = {next(iter(self.remaining[e.parent])): e.amount}
            if parts.keys() - self.remaining[e.parent].keys():
                self.issue("chargeback_allocation_required", e, block=False)
            if e.amount > self.entries[e.parent].amount:
                self.issue("chargeback_exceeds_capture", e)
            for line, n in parts.items():
                exposure[e.parent, line] += n
                if exposure[e.parent, line] > self.remaining[e.parent].get(line, 0):
                    self.issue("aggregate_exposure", e, block=False, line=line)
            self.add(e, field, parts)
            overlaps = any(
                p.parent == e.parent
                and any(n and (line in parts or "_order" in parts) for line, n in credited.items())
                for p, credited in refunds.values()
            )
            if overlaps:
                self.issue(
                    "credit_overlap" if field == "final_credit" else "open_overlap", e, block=False
                )

    def context(self):
        events = self.records
        disputes = {}
        seen = {}
        for e in events:
            if e.kind == "dispute":
                if e.parent not in self.remaining or e.line not in self.remaining[e.parent]:
                    self.issue("dispute_line_required", e, block=False)
                sig = (e.parent, e.line)
                if sig in seen and seen[sig] != e.key:
                    self.issue("possible_duplicate_dispute", e, block=False, other=seen[sig])
                seen[sig] = e.key
                disputes[e.key] = e
                self.disputes.append(
                    {"id": e.key, "line": e.line, "posting": e.parent, "ref": e.ref}
                )
            if e.kind in ("close", "reopen"):
                prior = disputes.get(e.parent)
                expected = ("close",) if e.kind == "reopen" else ("dispute", "reopen")
                if not prior or prior.kind not in expected:
                    self.issue("missing_decision_link", e, block=False)
                else:
                    disputes[e.key] = e
                    self.disputes.append(
                        {
                            "id": e.key,
                            "prior": prior.ref,
                            "reason": e.reason,
                            "state": e.kind,
                            "ref": e.ref,
                        }
                    )
            if e.kind == "return":
                self.returns.append(
                    {"line": e.line, "quantity": e.quantity, "state": e.state, "ref": e.ref}
                )
            if e.kind == "replacement":
                self.replacements.append({"original": e.parent, "replacement": e.key, "ref": e.ref})
            if e.kind == "shipment":
                for c in events:
                    if (
                        c.kind == "cancel"
                        and c.parent == e.parent
                        and self.view.order(c, e) == "before"
                    ):
                        self.issue(
                            "fulfillment_evidence_required", e, block=False, cancellation=c.ref
                        )
            if e.kind == "document":
                for o in events:
                    if (
                        o.kind == "order"
                        and o.key == e.parent
                        and self.view.order(e, o) == "before"
                    ):
                        self.issue("possible_backdating", e, block=False, order=o.ref)
            if e.kind == "promotion":
                self.totals[bucket(e)]["captured"] += 0

    def result(self):
        self.identify()
        self.captures()
        self.credits()
        self.context()
        audit = self.view.audit
        if audit["untrusted_count"] or audit["quarantine"] or audit["monetary_time_gap"]:
            self.issue("incomplete_history")
        if self.entries or self.totals:
            markers = [
                e
                for e in self.records
                if e.kind == "coverage"
                and e.recorded == datetime.fromisoformat(audit["cutoff"])
                and self.view.intervals[e.identity] is not None
                and self.view.intervals[e.identity].start == e.recorded
            ]
            needed = {e.identity[:2] for e in self.entries.values()}
            covered = {
                e.identity[:2]
                for e in markers
                if e.source in ("ledger", "processor") and e.state == "complete"
            }
            if (
                not covered
                or needed - covered
                or any(
                    e.state != "complete" or e.source not in ("ledger", "processor")
                    for e in markers
                )
            ):
                self.issue("coverage_required")
        for line in sorted({row["line"] for row in self.returns}):
            received = sum(
                row["quantity"]
                for row in self.returns
                if row["line"] == line and row["state"] == "received"
            )
            bought = sum(
                sum(p.quantity for p in e.parts if p.line == line)
                if e.parts
                else e.quantity
                if e.line == line
                else 0
                for e in self.entries.values()
                if e.key in self.remaining
            )
            if bought and received > bought:
                self.issue(
                    "return_quantity_exceeded", line=line, received=received, purchased=bought
                )

        def summary(values):
            net = values["captured"] - values["capture_reversed"] - values["refunded"]
            return {
                **{
                    k: values[k]
                    for k in (
                        "captured",
                        "refunded",
                        "capture_reversed",
                        "refund_reversed",
                        "pending",
                        "requested",
                        "open_chargeback",
                        "lost_exposure",
                        "final_credit",
                        "fees",
                    )
                },
                "unrefunded": None if self.blocked else net,
            }

        return {
            **audit,
            "issues": self.issues,
            "unmatched": self.unmatched,
            "disposition": "withhold" if self.blocked else "escalate" if self.issues else "review",
            "legs": [
                {"leg": leg, "currency": cur, **summary(v), "citations": self.citations[leg, cur]}
                for (leg, cur), v in sorted(self.totals.items())
            ],
            "lines": [
                {
                    "leg": leg,
                    "currency": cur,
                    "line": line,
                    **summary(v),
                    "disputes": [
                        d["id"]
                        for d in self.disputes
                        if d.get("line") == line
                        and d["posting"] in self.remaining
                        and bucket(self.entries[d["posting"]]) == (leg, cur)
                    ],
                }
                for (leg, cur, line), v in sorted(self.lines.items())
            ],
            "authorizations": self.accounts,
            "conversions": self.fx,
            "disputes": self.disputes,
            "returns": self.returns,
            "replacements": self.replacements,
            "request_count": len(self.requests),
            "relations": [e.key for e in self.records if e.kind == "relationship"],
        }


class Projection(dict):
    """Keep immutable replay inputs outside the public JSON representation."""

    def verify(self, grant, cutoff):
        events, mark, zone = self.inputs
        replay = history(events, grant, cutoff, mark, zone)
        if hasattr(self, "receipts"):
            attempts, untrusted, quarantine = self.receipts
            replay.audit["attempts"] = list(attempts)
            replay.audit["untrusted_count"] = untrusted
            replay.audit["quarantine"] = list(quarantine)
        return self == Ledger(replay).result()


def report(events, grant: Grant, cutoff, watermark, policy_zone="UTC"):
    events = tuple(events)
    output = Projection(Ledger(history(events, grant, cutoff, watermark, policy_zone)).result())
    output.inputs = (events, watermark, policy_zone)
    return output


def changes(earlier, later):
    """Compare two independently authorized packets without modifying either one."""
    if earlier["case"] != later["case"]:
        raise ValueError("different_cases")

    def keys(packet, kind=None):
        return {
            (r["source"], r["account"], r["ref"])
            for r in packet["timeline"]
            if kind is None or r["kind"] == kind
        }

    return {
        "new_sources": sorted(keys(later) - keys(earlier)),
        "removed_sources": sorted(keys(earlier) - keys(later)),
        "policy_changed": keys(later, "policy") != keys(earlier, "policy"),
        "cutoffs": [earlier["cutoff"], later["cutoff"]],
    }
