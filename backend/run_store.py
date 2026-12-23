"""Durable per-run checkpoints. Terminal outcomes and cancellation win over late writes."""

import json
import sqlite3
import weakref
from threading import RLock

from .runtime import digest


class Changed(Exception):
    pass


class Journal:
    def __init__(self, path=":memory:", *, connection=None, lock=None):
        self.pg = connection is not None
        if self.pg:
            self.db = connection
            self.lock = lock
            self.cleanup = lambda: None
            self.execute("""CREATE TABLE IF NOT EXISTS runs (
             id TEXT PRIMARY KEY, scope TEXT NOT NULL, version INTEGER NOT NULL,
             state TEXT NOT NULL, terminal TEXT)""")
            return
        self.lock = RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=5)
        self.cleanup = weakref.finalize(self, self.db.close)
        with self.db:
            self.execute("""CREATE TABLE IF NOT EXISTS runs (
             id TEXT PRIMARY KEY, scope TEXT NOT NULL, version INTEGER NOT NULL,
             state TEXT NOT NULL, terminal TEXT)""")

    def execute(self, sql, args=()):
        if self.pg:
            sql = sql.replace("runs", "review_checkpoints").replace("?", "%s")
        return self.db.execute(sql, args)

    def transaction(self):
        return self.db.transaction() if self.pg else self.db

    def forget(self, key):
        with self.lock, self.transaction():
            self.execute("DELETE FROM runs WHERE id=?", (key,))

    def open(self, key, scope, initial):
        with self.lock, self.transaction():
            self.execute(
                "INSERT INTO runs VALUES(?,?,0,?,NULL) ON CONFLICT DO NOTHING",
                (key, scope, json.dumps(initial)),
            )
            row = self.execute(
                "SELECT scope,version,state,terminal FROM runs WHERE id=?", (key,)
            ).fetchone()
            if row[0] != scope:
                raise PermissionError
            return row[1], json.loads(row[2]), json.loads(row[3]) if row[3] else None

    def save(self, key, scope, version, state, terminal=None):
        with self.lock, self.transaction():
            updated = self.execute(
                """UPDATE runs SET version=version+1,state=?,terminal=?
              WHERE id=? AND scope=? AND version=? AND terminal IS NULL""",
                (
                    json.dumps(state),
                    json.dumps(terminal) if terminal else None,
                    key,
                    scope,
                    version,
                ),
            ).rowcount
            if not updated:
                raise Changed
        return version + 1

    def cancel(self, key, scope):
        with self.lock, self.transaction():
            return (
                self.execute(
                    """UPDATE runs SET version=version+1, terminal=?
              WHERE id=? AND scope=? AND terminal IS NULL""",
                    (json.dumps(status("cancelled", "cancelled")), key, scope),
                ).rowcount
                == 1
            )

    def stopped(self, key, scope):
        with self.lock:
            return bool(
                self.execute(
                    "SELECT 1 FROM runs WHERE id=? AND scope=? AND terminal IS NOT NULL",
                    (key, scope),
                ).fetchone()
            )

    def close(self):
        self.cleanup()


def status(reason, execution="failed"):
    return {
        "execution": execution,
        "disposition": "withhold",
        "review": "pending",
        "reasons": [reason],
        "report": None,
    }


def disagreement(a, b):
    if not a.get("report") or not b.get("report") or a["manifest"] != b["manifest"]:
        return {"comparable": False}
    return {
        "comparable": True,
        "different": digest(a["report"]) != digest(b["report"]),
        "outcomes": [a["run"], b["run"]],
    }
