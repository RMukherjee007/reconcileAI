"""Scoped PostgreSQL event ingestion, transactional outbox and read-only replay."""

from collections import Counter
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .domain import require_aware
from .events import Fact
from .history import history
from .ledger import Ledger, Projection
from .temporal import Grant


def append(conn, events):
    results = []
    with conn.transaction():
        for e in events:
            result = conn.execute(
                "SELECT * FROM investigation.post_event(%s,%s)", (Jsonb(e.payload()), e.invalid())
            ).fetchone()
            results.append(result)
    return results


def project(conn, limit=100):
    return conn.execute("SELECT investigation.project_batch(%s)", (limit,)).fetchone()[0]


def pin(conn, case_id, run_id, cutoff, policy_zone="UTC"):
    require_aware(cutoff)
    ZoneInfo(policy_zone)
    return conn.execute(
        "SELECT investigation.pin_ledger(%s,%s,%s,%s)", (case_id, run_id, cutoff, policy_zone)
    ).fetchone()[0]


def read_ledger(conn, case_id, run_id):
    # Session identity, access caps and restrictions are checked inside ledger_feed.
    rows = conn.execute(
        "SELECT * FROM investigation.ledger_feed(%s,%s)", (case_id, run_id)
    ).fetchall()
    if not rows:
        raise PermissionError("No visible ledger")
    _, _, cutoff, mark, zone, *_ = rows[0]
    events = [Fact.decode(payload, seq) for seq, payload, *_ in rows if payload is not None]
    view = history(events, Grant("reviewer", case_id, allow_overlap=True), cutoff, mark, zone)
    counts = Counter()
    for *_, status, reason, ref in rows:
        if status == "untrusted":
            view.audit["untrusted_count"] += 1
            continue
        counts[tuple(ref)] += 1
        if status in ("rejected", "collision"):
            view.audit["quarantine"].append((tuple(ref), reason))
    view.audit["attempts"] = sorted(counts.items())
    result = Projection(Ledger(view).result())
    result.inputs = (tuple(events), mark, zone)
    result.receipts = (
        tuple(view.audit["attempts"]),
        view.audit["untrusted_count"],
        tuple(view.audit["quarantine"]),
    )
    return result
