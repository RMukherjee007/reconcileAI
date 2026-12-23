"""Scope and time filters run before any domain inference."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from .domain import AUTHORITY, Kind, Observation, Snapshot, require_aware


@dataclass(frozen=True, slots=True)
class Grant:
    role: str
    case_id: str
    allow_overlap: bool = False
    revoked: bool = False


def select(
    records: Iterable[Observation], case_id: str, cutoff: datetime, watermark: int, grant: Grant
) -> Snapshot:
    require_aware(cutoff)
    if grant.revoked or grant.role != "reviewer" or grant.case_id != case_id:
        raise PermissionError("Access denied")
    if type(watermark) is not int or watermark < 0:
        raise ValueError("Invalid commit watermark")
    visible = {}
    for row in records:
        if row.case_id != case_id or row.recorded > cutoff or row.sequence > watermark:
            continue
        if row.kind == Kind.REUSE and not grant.allow_overlap:
            continue
        if row.kind == Kind.REUSE and row.value != "overlap":
            raise ValueError("Only a non-identifying overlap signal is supported")
        if row.source != AUTHORITY[row.kind] or row.currency != "INR":
            raise ValueError("Unsupported evidence source or currency")
        if row.occurred > row.recorded:
            raise ValueError("Unverified future occurrence")
        if visible.setdefault(row.ref, row) != row:
            raise ValueError("Conflicting evidence identifier")
    ordered = sorted(visible.values(), key=lambda row: (row.occurred, row.sequence, row.ref))
    return Snapshot(case_id, cutoff, watermark, tuple(ordered))
