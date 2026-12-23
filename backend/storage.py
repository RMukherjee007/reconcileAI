"""PostgreSQL adapter for synthetic observation feeds and scoped reads."""

from collections.abc import Iterable
from dataclasses import astuple
from datetime import datetime

from psycopg import Connection

from .domain import Kind, Observation, require_aware


def ingest(conn: Connection, rows: Iterable[Observation], documents=()):
    with conn.transaction(), conn.cursor() as cursor:
        with cursor.copy("COPY investigation.observation FROM STDIN") as stream:
            for row in rows:
                stream.write_row(astuple(row))
        with cursor.copy("COPY investigation.document FROM STDIN") as stream:
            for doc in documents:
                stream.write_row((doc["case_id"], doc["ref"], doc["version"], doc["body"]))


def read(conn: Connection, case_id: str, cutoff: datetime, watermark: int):
    require_aware(cutoff)
    rows = conn.execute(
        "SELECT * FROM investigation.read_case(%s, %s, %s)", (case_id, cutoff, watermark)
    ).fetchall()
    if not rows:
        raise PermissionError("No visible evidence")
    return tuple(Observation(case, ref, Kind(kind), *rest) for case, ref, kind, *rest in rows)
