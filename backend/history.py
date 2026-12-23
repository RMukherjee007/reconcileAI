"""As-of selection, revision chains and conservative timestamp comparisons."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .domain import require_aware
from .events import MONEY, Fact
from .temporal import Grant


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime


def localize(value: datetime, zone: str | None):
    if value.tzinfo is not None:
        return value.astimezone(UTC)
    if not zone:
        raise ValueError("offset_required")
    tz = ZoneInfo(zone)
    possible = set()
    for fold in (0, 1):
        utc = value.replace(tzinfo=tz, fold=fold).astimezone(UTC)
        if utc.astimezone(tz).replace(tzinfo=None) == value:
            possible.add(utc)
    if not possible:
        raise ValueError("nonexistent_local_time")
    if len(possible) > 1:
        raise ValueError("ambiguous_offset_required")
    return possible.pop()


def interval(row: Fact):
    if not row.occurred:
        return None
    value = datetime.fromisoformat(row.occurred)
    precision = "day" if len(row.occurred) == 10 else row.precision
    if precision == "day":
        value = value.replace(hour=0, minute=0, second=0, microsecond=0)
    elif precision == "minute":
        value = value.replace(second=0, microsecond=0)
    elif precision != "instant":
        raise ValueError("unknown_precision")
    first = localize(value, row.zone)
    if precision == "day":
        end = localize(value + timedelta(days=1), row.zone)
    elif precision == "minute":
        end = first + timedelta(minutes=1)
    else:
        end = first + timedelta(microseconds=1)
    return Interval(first, end)


def compare(left: Interval | None, right: Interval | None):
    if left is None or right is None:
        return "uncertain"
    if left.end <= right.start:
        return "before"
    if right.end <= left.start:
        return "after"
    if left == right and left.end - left.start == timedelta(microseconds=1):
        return "tie"
    return "uncertain"


@dataclass(frozen=True)
class History:
    active: tuple[Fact, ...]
    intervals: dict
    uncertain: frozenset
    audit: dict

    def order(self, a, b):
        if a.identity in self.uncertain or b.identity in self.uncertain:
            return "uncertain"
        return compare(self.intervals.get(a.identity), self.intervals.get(b.identity))


def history(events, grant: Grant, cutoff: datetime, watermark: int, policy_zone="UTC"):
    require_aware(cutoff)
    if grant.revoked or grant.role != "reviewer" or not grant.case_id:
        raise PermissionError("Access denied")
    if type(watermark) is not int or watermark < 0:
        raise ValueError("invalid_watermark")
    tz = ZoneInfo(policy_zone)
    rows = sorted(
        (
            e
            for e in events
            if e.case_id == grant.case_id
            and e.sequence <= watermark
            and e.recorded <= cutoff
            and (e.kind != "relationship" or grant.allow_overlap)
        ),
        key=lambda e: (e.sequence, e.identity),
    )
    received = {}
    latest = {}
    revisions = []
    skipped = []
    gaps = 0
    attempts = Counter()
    for event in rows:
        if not event.trusted_recording:
            gaps += 1
            continue
        ident = event.identity
        attempts[ident] += 1
        old = received.get(ident)
        if old is not None:
            if old.payload() != event.payload():
                skipped.append((ident, "event_key_collision"))
            continue
        problem = event.invalid()
        if problem:
            skipped.append((ident, problem))
            continue
        received[ident] = event
        if event.previous:
            prior = (*ident[:2], event.previous)
            previous = latest.get(prior)
            if (
                not previous
                or previous.kind != event.kind
                or previous.key != event.key
                or (previous.recorded, previous.sequence) >= (event.recorded, event.sequence)
            ):
                skipped.append((ident, "invalid_correction"))
                continue
            del latest[prior]
            revisions.append({"from": prior, "to": ident, "withdrawn": event.withdrawn})
        elif event.withdrawn:
            skipped.append((ident, "missing_withdrawal_target"))
            continue
        latest[ident] = event
    spans = {}
    active = []
    uncertain = set()
    flags = []
    scheduled = []
    positions = defaultdict(list)
    for e in latest.values():
        if e.withdrawn:
            continue
        try:
            span = interval(e)
        except (ValueError, ZoneInfoNotFoundError, OverflowError) as error:
            skipped.append(
                (
                    e.identity,
                    str(error)
                    if str(error)
                    in {"nonexistent_local_time", "ambiguous_offset_required", "offset_required"}
                    else "invalid_time",
                )
            )
            continue
        if e.kind == "scheduled":
            scheduled.append(e.payload())
            continue
        if span is None:
            flags.append((e.identity, "unknown_occurrence"))
            uncertain.add(e.identity)
        elif span.start > e.recorded:
            if e.source == "device":
                flags.append((e.identity, "clock_skew"))
                uncertain.add(e.identity)
            else:
                skipped.append((e.identity, "future_completion"))
                continue
        spans[e.identity] = span
        active.append(e)
        if e.position is not None:
            positions[e.identity[:2]].append(e)
    for group in positions.values():
        group.sort(key=lambda x: x.position)
        for a, b in zip(group, group[1:]):
            if a.position == b.position or compare(spans[a.identity], spans[b.identity]) == "after":
                uncertain.update((a.identity, b.identity))
                flags.append((b.identity, "source_order_conflict"))
    active.sort(
        key=lambda x: (
            spans[x.identity].start if spans[x.identity] else datetime.max.replace(tzinfo=UTC),
            x.identity,
        )
    )
    days = defaultdict(list)
    timeline = []
    ties = defaultdict(list)
    for e in active:
        span = spans[e.identity]
        if span and e.identity not in uncertain:
            start_day = span.start.astimezone(tz).date()
            if (span.end - timedelta(microseconds=1)).astimezone(tz).date() == start_day:
                days[start_day.isoformat()].append(e.ref)
            if span.end - span.start == timedelta(microseconds=1):
                ties[span.start].append(e.identity)
        timeline.append(
            {
                **e.payload(),
                "sequence": e.sequence,
                "utc": span.start.isoformat() if span else None,
                "end_exclusive": span.end.isoformat() if span else None,
                "order_uncertain": e.identity in uncertain,
            }
        )
    monetary_gap = any(e.kind in MONEY and e.identity in uncertain for e in active)
    audit = {
        "case": grant.case_id,
        "cutoff": cutoff.isoformat(),
        "watermark": watermark,
        "policy_zone": policy_zone,
        "days": dict(days),
        "timeline": timeline,
        "scheduled": scheduled,
        "ties": [ids for ids in ties.values() if len(ids) > 1],
        "warnings": flags,
        "quarantine": skipped,
        "untrusted_count": gaps,
        "revisions": revisions,
        "attempts": [(key, count) for key, count in sorted(attempts.items())],
        "monetary_time_gap": monetary_gap,
    }
    return History(tuple(active), spans, frozenset(uncertain), audit)
