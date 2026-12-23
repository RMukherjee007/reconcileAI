"""Transactional synthetic review service. A tombstone always precedes cleanup."""

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import RLock
from time import perf_counter
from uuid import uuid4
from weakref import WeakValueDictionary

from fastapi import HTTPException
from neo4j.exceptions import ServiceUnavailable, SessionExpired

from simulator.review import fixtures, materialize

from .casework import build, perform
from .projections import StaleProjection
from .run_store import Journal
from .runtime import digest, source_digest


def now():
    return datetime.now(UTC).isoformat()


def clean(reason):
    value = re.sub(
        r"(?i)https?://\S+|\S+@\S+|\b(?:private|secret|canary)[\w-]*|(?:\d[ -]?){6,}",
        "[redacted]",
        reason.strip(),
    )
    if len(value) < 3:
        raise HTTPException(422, "A reason is required")
    return value


PRINCIPALS = ("maya", "noah", "admin", "ingest")


def allowed(data, actor):
    return actor in data.get("grants", ()) and actor not in data["denied"]


class Store:
    """One transactional document per case. PostgreSQL uses row locks across workers."""

    def __init__(self, path=":memory:", connection=None, replica=None):
        self.replica = replica
        self.pg = connection is not None
        self.lock = RLock()
        self.db = (
            connection
            if self.pg
            else sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        )
        self.journal = Journal(
            ":memory:" if str(path) == ":memory:" else str(path) + ".jobs",
            connection=connection,
            lock=self.lock,
        )
        self.offline = False
        self.failed_target = None
        self.profile = {
            "model": "scripted-v1",
            "policy": "synthetic-v4",
            "embedding": "local-v1",
            "runtime": source_digest(),
        }
        if replica:
            self.profile["embedding"] = replica.model.version
        self.provider = None
        self.before_commit = None
        self.audit = []
        self.active = WeakValueDictionary()
        self.projectors = WeakValueDictionary()
        self.stats = {"runs": 0, "denials": 0, "reviews": 0, "failures": 0}
        with self.lock:
            self.sql(
                "CREATE TABLE IF NOT EXISTS review_cases (id TEXT PRIMARY KEY, body TEXT NOT NULL)"
            )
            for case, title, source in fixtures():
                data = {
                    "id": case,
                    "title": title,
                    "source": source,
                    "version": 1,
                    "revision": 0,
                    "state": "pending",
                    "assigned": None,
                    "denied": [],
                    "grants": list(PRINCIPALS),
                    "removed": False,
                    "history": [],
                    "jobs": {},
                    "latest": None,
                    "effects": {},
                    "outbox": [],
                    "attempts": [],
                    "errors": [],
                    "receipts": {},
                }
                self.sql(
                    "INSERT INTO review_cases VALUES(?,?) ON CONFLICT DO NOTHING",
                    (case, json.dumps(data)),
                )
        self.migrate()
        self.recover()

    def migrate(self):
        # Upgrade pre-grant demo records and repair legacy tombstone collisions.
        for (case,) in self.sql("SELECT id FROM review_cases").fetchall():
            with self.edit(case, write=True, removed=True) as d:
                if d["removed"]:
                    continue
                d.setdefault(
                    "grants", list(PRINCIPALS) if case in {c for c, _, _ in fixtures()} else []
                )
                if d["assigned"]:
                    d.setdefault("independent_of", "maya" if d["assigned"] == "noah" else "noah")
                if d["assigned"] in d["denied"]:
                    d["independent_of"] = "maya" if d["assigned"] == "noah" else "noah"
                    d["assigned"] = None
                high = {}
                for u in d["source"]["updates"]:
                    ref = u["ref"]
                    if u["version"] <= high.get(ref, 0):
                        u["version"] = high[ref] + 1
                        d["effects"].clear()
                        d["outbox"] = [
                            dict(target=t, version=d["version"]) for t in ("graph", "search")
                        ]
                    high[ref] = u["version"]

    def sql(self, query, args=()):
        if self.offline:
            raise HTTPException(503, "Store unavailable")
        return self.db.execute(query.replace("?", "%s") if self.pg else query, args)

    def close(self):
        self.journal.close()
        self.db.close()

    @contextmanager
    def edit(self, case, actor=None, *, write=False, removed=False):
        with self.lock:
            if write:
                self.sql("BEGIN" if self.pg else "BEGIN IMMEDIATE")
            try:
                row = self.sql(
                    "SELECT body FROM review_cases WHERE id=?"
                    + (" FOR UPDATE" if self.pg and write else ""),
                    (case,),
                ).fetchone()
                if not row:
                    raise HTTPException(404, "Unavailable")
                data = json.loads(row[0])
                if actor is not None and not allowed(data, actor):
                    self.stats["denials"] += 1
                    self.audit.append(
                        {"event": "read_denied", "actor": digest(actor), "time": now()}
                    )
                    raise HTTPException(403, "Unavailable")
                if data["removed"] and not removed:
                    raise HTTPException(410, "Restricted")
                yield data
                if write:
                    self.sql("UPDATE review_cases SET body=? WHERE id=?", (json.dumps(data), case))
                    self.sql("COMMIT")
            except BaseException:
                if write:
                    self.db.rollback()
                raise

    def summary(self, d):
        return {
            k: d[k] for k in ("id", "title", "version", "revision", "state", "assigned", "latest")
        }

    def listing(self, actor):
        with self.lock:
            all_cases = [
                json.loads(r[0])
                for r in self.sql("SELECT body FROM review_cases ORDER BY id").fetchall()
            ]
        return [self.summary(d) for d in all_cases if not d["removed"] and allowed(d, actor)]

    def detail(self, case, actor):
        with self.edit(case, actor) as d:
            return {
                **self.summary(d),
                "history": d["history"],
                "runs": [
                    {k: j[k] for k in ("id", "version", "status", "previous", "time", "equivalent")}
                    for j in d["jobs"].values()
                ],
                "projection_pending": bool(d["outbox"]),
                "can_advance": d["source"]["stage"] < 1,
                "awaiting_reassignment": bool(d.get("independent_of") and not d["assigned"]),
            }

    def change(self, d, revision):
        if d["revision"] != revision:
            raise HTTPException(409, {"reason": "stale_revision", "current": self.summary(d)})

    def record(self, d, actor, action, reason, **extra):
        d["revision"] += 1
        d["history"].append(
            {
                "actor": actor,
                "action": action,
                "reason": clean(reason),
                "at": now(),
                "version": d["version"],
                "revision": d["revision"],
                "run": d["latest"],
                **extra,
            }
        )

    def ingest(self, case, actor, payload):
        with self.edit(case, actor, write=True) as d:
            key = digest([actor, payload["key"]])
            if key in d["receipts"]:
                fingerprint, answer = d["receipts"][key]
                if fingerprint != digest(payload):
                    raise HTTPException(409, "Key conflict")
                return answer
            self.change(d, payload["revision"])
            src = d["source"]
            if payload["kind"] == "advance":
                if src["stage"] >= 1:
                    answer = self.summary(d)
                    d["receipts"][key] = [digest(payload), answer]
                    return answer
                src["stage"] += 1
            else:
                ref = payload["ref"]
                received = materialize(case, src)[-1] + timedelta(microseconds=1)
                prior = [r for r in src["updates"] if r["ref"] == ref]
                if payload["kind"] == "withdraw" and (not prior or prior[-1]["withdrawn"]):
                    raise HTTPException(404, "Unavailable")
                if payload["kind"] == "submit" and not payload["body"].strip():
                    raise HTTPException(422, "Evidence required")
                if payload["kind"] == "withdraw":
                    src["updates"] = [u for u in src["updates"] if u["ref"] != ref]
                src["updates"].append(
                    {
                        "ref": ref,
                        "version": max((r["version"] for r in prior), default=0) + 1,
                        "recorded": received.isoformat(),
                        "producer": actor,
                        "received_at": now(),
                        "body": payload["body"] if payload["kind"] == "submit" else "",
                        "withdrawn": payload["kind"] == "withdraw",
                    }
                )
            build(case, src, "indexer", d["version"] + 1)
            d["version"] += 1
            d["state"] = "reopened"
            d["effects"].clear()
            for job in d["jobs"].values():
                if job["status"] != "superseded":
                    job["status"] = "superseded"
                if payload["kind"] == "withdraw":
                    job.pop("result", None)
                    self.forget(job["checkpoint"])
            self.record(d, actor, payload["kind"], payload["reason"])
            d["outbox"] = [{"target": t, "version": d["version"]} for t in ("graph", "search")]
            answer = self.summary(d)
            d["receipts"][key] = [digest(payload), answer]
        self.drain(case)
        return answer

    def drain(self, case):
        # Serialize a case's external writes without holding the global SQL lock.
        with self.lock:
            gate = self.projectors.setdefault(case, RLock())
        with gate:
            with self.edit(case, removed=True) as d:
                removed = d["removed"]
                tasks = d["outbox"]
                source = d["source"]
                version = d["version"]
            if removed:
                with self.edit(case, write=True, removed=True) as d:
                    self.purge(d)
                return
            if not tasks:
                return
            snap, *_ = build(case, source, "indexer", version)
            for task in tasks:
                target = task["target"]
                with self.edit(case, removed=True) as live:
                    if live["removed"] or live["version"] != version:
                        return
                error = None
                embedding = self.profile["embedding"]
                if target == self.failed_target:
                    error = RuntimeError()
                elif self.replica:
                    try:
                        self.replica.project(case, target, snap)
                    except (
                        ConnectionError,
                        TimeoutError,
                        ServiceUnavailable,
                        SessionExpired,
                        StaleProjection,
                    ) as exc:
                        error = exc
                with self.edit(case, write=True, removed=True) as live:
                    if live["removed"] or live["version"] != version or task not in live["outbox"]:
                        return
                    live["attempts"].append({**task, "at": now(), "failed": error is not None})
                    if error:
                        current = live["outbox"][live["outbox"].index(task)]
                        current["fallback"] = target == "search" and isinstance(
                            error, (ConnectionError, TimeoutError)
                        )
                        current["failures"] = current.get("failures", 0) + 1
                        if current["failures"] >= 3 and not current["fallback"]:
                            live["quarantined"] = True
                        continue
                    refs = (
                        sorted(snap.graph.edges)
                        if target == "graph"
                        else sorted(
                            digest([c.span.ref, c.span.version, c.span.checksum])
                            for c in snap.packet.claims
                            if not c.uncertain
                        )
                    )
                    live["effects"][target] = dict(version=version, refs=refs, embedding=embedding)
                    live["outbox"].remove(task)
                    if not live["outbox"]:
                        live.pop("quarantined", None)

    def recover(self):
        with self.lock:
            pending = [
                case
                for case, body in self.sql("SELECT id,body FROM review_cases").fetchall()
                if json.loads(body)["outbox"]
            ]
        for case in pending:
            self.recover_case(case)
        self.recover_profiles()

    def recover_case(self, case):
        try:
            self.drain(case)
        except (
            ValueError,
            ConnectionError,
            TimeoutError,
            ServiceUnavailable,
            SessionExpired,
            StaleProjection,
        ):
            with self.edit(case, write=True, removed=True) as d:
                d["attempts"].append(dict(at=now(), failed=True, target="recovery"))
                d["quarantined"] = True

    def recover_profiles(self):
        with self.lock:
            outdated = [
                case
                for case, body in self.sql("SELECT id,body FROM review_cases").fetchall()
                if not json.loads(body)["removed"]
                and not json.loads(body).get("quarantined")
                and any(
                    j["status"] == "complete" and j["profile"] != self.profile
                    for j in json.loads(body)["jobs"].values()
                )
            ]
        for case in outdated:
            with self.edit(case, write=True) as d:
                for job in d["jobs"].values():
                    if job["status"] == "complete" and job["profile"] != self.profile:
                        job["status"] = "superseded"
                        d["state"] = "reopened"
                        d["effects"].clear()
                        d["outbox"] = [
                            {"target": t, "version": d["version"]} for t in ("graph", "search")
                        ]
                        self.record(d, "system", "reopen", "Configuration changed")
            self.recover_case(case)

    def forget(self, checkpoint):
        self.journal.forget(checkpoint)

    def purge(self, d):
        if self.replica:
            self.replica.purge(d["id"])
        for job in d["jobs"].values():
            self.forget(job["checkpoint"])
        for field in ("jobs", "receipts", "effects", "source"):
            d[field] = {}
        for field in ("history", "outbox", "attempts", "errors"):
            d[field] = []
        d["latest"] = None
        d["title"] = "Restricted"
        d["state"] = "restricted"

    def remove(self, case, reason, *, interrupt=False):
        clean(reason)
        with self.edit(case, write=True, removed=True) as d:
            d["removed"] = True
            d["outbox"] = [{"target": "purge"}]
        if not interrupt:
            self.drain(case)
        return {"restricted": True, "purged": not interrupt}

    def investigate(self, case, actor, key, version, *, pause=None, replay=None):
        with self.lock:
            gate = self.active.setdefault((case, actor, key), RLock())
        with gate:
            return self._investigate(case, actor, key, version, pause=pause, replay=replay)

    def _investigate(self, case, actor, key, version, *, pause, replay):
        start = perf_counter()
        scoped = digest([actor, key])
        profile = dict(self.profile)
        with self.edit(case, actor, write=True) as d:
            if d.get("quarantined"):
                raise HTTPException(503, "Recovery pending")
            if d["version"] != version:
                raise HTTPException(409, "Evidence changed")
            old = d["jobs"].get(scoped)
            if old and (old["version"] != version or old.get("replay") != replay):
                raise HTTPException(409, "Request key conflict")
            if old and old["profile"] == profile and old["status"] == "complete":
                return self.present(d, old)
            if d["state"] not in ("pending", "reopened"):
                raise HTTPException(409, "Reopen before investigating")
            if old and old["status"] == "superseded":
                raise HTTPException(409, "Report superseded")
            if replay:
                origin = next((j for j in d["jobs"].values() if j["id"] == replay), None)
                if not origin:
                    raise HTTPException(404, "Unavailable")
                if origin["version"] != version or "result" not in origin:
                    raise HTTPException(410, "Replay restricted")
            for target in ("search", "graph"):
                effect = d["effects"].get(target, {})
                if effect.get("version") != version or (
                    target == "search" and effect.get("embedding") != profile["embedding"]
                ):
                    if not any(t["target"] == target for t in d["outbox"]):
                        d["outbox"].append({"version": version, "target": target})
                    d["effects"].pop(target, None)
            if old and old["profile"] != profile:
                old["status"] = "superseded"
                d["jobs"][old["id"]] = d["jobs"].pop(scoped)
            if not old or old["profile"] != profile:
                previous = old or next(
                    (x for x in d["jobs"].values() if x["id"] == (replay or d["latest"])), None
                )
                if replay and not previous:
                    raise HTTPException(404, "Unavailable")
                run = uuid4().hex
                job = {
                    "id": run,
                    "version": version,
                    "status": "running",
                    "previous": previous["id"] if previous else None,
                    "checkpoint": digest([actor, run]),
                    "profile": profile,
                    "time": now(),
                    "replay": replay,
                    "equivalent": not previous
                    or (previous["profile"] == profile and previous["version"] == version),
                }
                d["jobs"][scoped] = job
            else:
                job = old
            source = d["source"]
            run = job["id"]
            prior_revision = d["revision"]
            pending = bool(d["outbox"])

        def guard():
            with self.edit(case, actor) as current:
                if current["version"] != version:
                    raise PermissionError

        if pending:
            self.drain(case)
        with self.edit(case, actor) as current:
            if any(not task.get("fallback") for task in current["outbox"]):
                raise HTTPException(503, "Index recovery pending")
            if current["outbox"]:
                source = {**source, "keyword_only": True}
        try:
            # Serialize projection access with withdrawal. The workflow can then run
            # on its own immutable snapshot while ingest proceeds.
            with self.lock:
                guard()
                frozen = build(case, source, actor, version, self.replica)
            result = perform(
                case,
                source,
                actor,
                version,
                run,
                self.journal,
                guard,
                pause=pause,
                provider=self.provider,
                frozen=frozen,
            )
        except (
            ConnectionError,
            TimeoutError,
            ServiceUnavailable,
            SessionExpired,
            StaleProjection,
        ) as exc:
            raise HTTPException(503, "Verified projections unavailable") from exc
        except (HTTPException, PermissionError) as exc:
            self.forget(job["checkpoint"])
            if isinstance(exc, HTTPException):
                raise
            return {"id": run, "status": "superseded", "version": version, "refresh": True}
        if pause:
            try:
                guard()
            except (HTTPException, PermissionError):
                self.forget(job["checkpoint"])
                raise HTTPException(409, "Checkpoint unavailable") from None
            return {"id": run, "status": "checkpoint"}
        if self.before_commit:
            self.before_commit()
        with self.edit(case, actor, write=True) as d:
            current = d["jobs"].get(scoped)
            if not current or current["id"] != run:
                raise HTTPException(409, "Superseded")
            if current["status"] == "complete":
                return self.present(d, current)
            if current["status"] == "superseded" or d["state"] not in ("pending", "reopened"):
                return {"id": run, "status": "superseded", "version": version, "refresh": True}
            if (
                d["version"] != version
                or self.profile != profile
                or d["revision"] != prior_revision
            ):
                current["status"] = "superseded"
                return {"id": run, "status": "superseded", "version": version, "refresh": True}
            if result["reasons"] == ["concurrent_attempt"]:
                raise HTTPException(409, "In progress")
            result["timing_ms"]["total"] = (perf_counter() - start) * 1000
            previous = next((j for j in d["jobs"].values() if j["id"] == current["previous"]), None)
            if previous:
                old_manifest = previous.get("result", {}).get("manifest")
                current["equivalent"] = bool(
                    current["equivalent"]
                    and old_manifest
                    and old_manifest == result.get("manifest")
                )
            current.update(status="complete", result=result)
            if d["latest"] != run:
                for other in d["jobs"].values():
                    if other["id"] == d["latest"]:
                        other["status"] = "superseded"
                d["latest"] = run
                d["revision"] += 1
                d["state"] = "second_review" if d.get("independent_of") else "pending"
            self.stats["runs"] += 1
            if result["execution"] != "completed":
                self.stats["failures"] += 1
            return self.present(d, current)

    def present(self, d, job):
        if d.get("quarantined"):
            raise HTTPException(503, "Recovery pending")
        if (
            job["status"] != "complete"
            or job["version"] != d["version"]
            or job["profile"] != self.profile
            or job["id"] != d["latest"]
        ):
            raise HTTPException(409, "Report superseded")
        return {
            **self.summary(d),
            "run": job["id"],
            "previous": job["previous"],
            "equivalent": job["equivalent"],
            "result": job["result"],
        }

    def read(self, case, actor, run):
        with self.edit(case, actor) as d:
            for j in d["jobs"].values():
                if j["id"] == run:
                    return self.present(d, j)
        raise HTTPException(404, "Unavailable")

    def review(self, case, actor, form):
        with self.edit(case, actor, write=True) as d:
            self.change(d, form["revision"])
            run = form["run"]
            job = next((j for j in d["jobs"].values() if j["id"] == run), None)
            if not job:
                raise HTTPException(404, "Unavailable")
            result = self.present(d, job)["result"]
            action = form["action"]
            if d.get("independent_of") and (actor == d["independent_of"] or not d["assigned"]):
                raise HTTPException(403, "Independent reassignment required")
            if d["assigned"] and d["assigned"] != actor:
                raise HTTPException(403, "Separate reviewer required")
            if (
                d["state"] in ("accepted", "overridden", "rejected", "awaiting_evidence")
                and action != "reopen"
            ):
                raise HTTPException(409, "Reopen first")
            if d["assigned"] and action == "reopen":
                raise HTTPException(409, "Second review required")
            if action == "accept" and (
                result["execution"] != "completed"
                or result["disposition"] != "ready_for_human_review"
            ):
                raise HTTPException(409, "Unresolved requirements")
            if action == "override" and (not form["replacement"] or not result["report"]):
                raise HTTPException(422, "A supported alternative is required")
            if action == "second_review":
                if d["assigned"]:
                    raise HTTPException(409, "Already assigned")
                other = "noah" if actor == "maya" else "maya"
                if not allowed(d, other):
                    raise HTTPException(409, "Reviewer unavailable")
                d["assigned"] = other
                d["independent_of"] = actor
            else:
                d.pop("independent_of", None)
                d["assigned"] = None
            if action != "override" and form["replacement"] is not None:
                raise HTTPException(422, "Unexpected replacement")
            form["missing"] = [clean(m) if len(m) >= 3 else m for m in form["missing"]]
            if action == "request_evidence" and not form["missing"]:
                raise HTTPException(422, "Missing item required")
            d["state"] = {
                "second_review": "second_review",
                "request_evidence": "awaiting_evidence",
                "accept": "accepted",
                "reject": "rejected",
                "override": "overridden",
                "reopen": "reopened",
            }[action]
            self.record(
                d,
                actor,
                action,
                form["reason"],
                missing=form["missing"],
                replacement=form["replacement"],
                assigned=d["assigned"],
            )
            if action in ("reject", "override"):
                d["errors"].append(
                    {
                        "version": d["version"],
                        "review": d["revision"],
                        "category": form["category"],
                        "actor": actor,
                        "adjudicated": False,
                    }
                )
            self.stats["reviews"] += 1
            return self.summary(d)
