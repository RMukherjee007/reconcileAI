"""Same-origin review API. Demo credentials are opt-in and synthetic only."""

import json
import secrets
import sqlite3
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .reviews import Store, now

ROOT = Path(__file__).resolve().parents[1]
Key = Annotated[str, Field(pattern=r"^[\w.-]{1,100}$")]
Reason = Annotated[str, Field(min_length=3, max_length=500)]
Category = Literal["evidence", "amount", "policy", "identity", "other"]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Investigation(Form):
    key: Key
    version: int = Field(ge=1)
    replay: Key | None = None


class Reasoned(Form):
    reason: Reason


class Evidence(Reasoned):
    revision: int
    key: Key
    kind: Literal["submit", "withdraw", "advance"]
    ref: str = Field(default="upload-1", pattern=r"^upload-[A-Za-z0-9_-]{1,42}$")
    body: str = Field(default="", max_length=12000)


class Review(Reasoned):
    run: Key
    revision: int
    action: Literal["accept", "reject", "override", "request_evidence", "second_review", "reopen"]
    replacement: Literal["request_evidence", "escalate"] | None = None
    missing: list[Annotated[str, Field(pattern=r"^[\w.:-]{1,100}$")]] = Field(
        default_factory=list, max_length=15
    )
    category: Category = "other"


class Decision(Form):
    category: Category


def sample(r):
    p = r["report"] or {}
    return {
        "execution": r["execution"],
        "disposition": r["disposition"],
        "reasons": r["reasons"],
        "amounts": [{k: a[k] for k in ("kind", "currency", "minor")} for a in p.get("amounts", [])],
        "findings": [f["reason"] for f in p.get("findings", [])],
        "retrieval": r["retrieval"],
        "policy": r["policy"]["applied"],
        "coverage": r.get("coverage", "unavailable"),
    }


def benchmarks():
    directory = ROOT / "reports"
    if (directory / "benchmark.json").exists():
        return json.loads((directory / "benchmark.json").read_text())
    for filename in ("phase6.json", "phase5.json", "unit.json"):
        path = directory / filename
        if path.exists():
            data = json.loads(path.read_text())["retrieval"]
            return {
                "quality": {k: m["summary"] for k, m in data["modes"].items()},
                "k": data["k"],
                "queries": len(data["modes"]["rules"]["queries"]),
                "latency": [],
            }
    baseline = ROOT / "examples/phase6/benchmark.json"
    if baseline.exists():
        return json.loads(baseline.read_text())
    raise HTTPException(503, "No local benchmark yet")


def create_app(store=None, *, tokens=None, demo=False):
    db = store or Store()
    app = FastAPI(title="ReconcileAI", version="6")
    app.state.store = db
    credentials = dict(tokens or {})
    if demo:
        app.add_middleware(
            TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
        )
        demo_keys = {actor: secrets.token_urlsafe(28) for actor in ("maya", "noah")}
        credentials.update({k: a for a, k in demo_keys.items()})

        @app.get("/api/demo/{actor}")
        def bootstrap(actor: Literal["maya", "noah"]):
            return {"token": demo_keys[actor]}

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
            }
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def validation(_, exc):
        return JSONResponse({"detail": "Invalid fields or missing rationale"}, 422)

    @app.exception_handler(psycopg.Error)
    @app.exception_handler(sqlite3.Error)
    async def unavailable(_, exc):
        return JSONResponse({"detail": "Storage unavailable"}, 503)

    def allow(*roles):
        def check(authorization: str = Header(default="")):
            actor = (
                credentials.get(authorization[7:]) if authorization.startswith("Bearer ") else None
            )
            if not actor:
                raise HTTPException(401, "Sign in required")
            if actor not in roles:
                raise HTTPException(403, "Permission required")
            return actor

        return Depends(check)

    reviewer = allow("maya", "noah")
    admin = allow("admin")
    research = allow("research", *(("maya", "noah") if demo else ()))
    base = "/api/cases/{case}"

    @app.get("/api/health")
    def health():
        with db.lock:
            db.sql("SELECT 1").fetchone()
        return {"status": "ok"}

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics(actor=admin):
        return "".join(f"reconcile_{key}_total {count}\n" for key, count in db.stats.items())

    @app.get("/api/benchmark")
    def comparison(actor=research):
        return benchmarks()

    @app.get("/api/cases")
    def listing(actor=reviewer):
        return db.listing(actor)

    @app.get(base)
    def detail(case: str, actor=reviewer):
        return db.detail(case, actor)

    @app.post(base + "/investigations")
    def run(case: str, form: Investigation, actor=reviewer):
        return db.investigate(case, actor, **form.model_dump())

    @app.get(base + "/reports/{run}")
    def report(case: str, run: str, actor=reviewer):
        return db.read(case, actor, run)

    @app.get(base + "/reports/{run}/{section}")
    def projection(
        case: str,
        run: str,
        section: Literal["timeline", "graph", "citations", "trace", "export"],
        offset: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
        actor=reviewer,
    ):
        data = db.read(case, actor, run)
        r = data["result"]
        if section == "export":
            return sample(r)
        rows = (
            (r["report"] or {}).get(section, []) if section == "citations" else r.get(section, [])
        )
        return {
            "version": data["version"],
            "revision": data["revision"],
            "items": rows[offset : offset + limit],
            "total": len(rows),
            "truncated": offset + limit < len(rows)
            or bool(section == "graph" and (r["graph_path"] or {}).get("truncated")),
            "unavailable": (section == "graph" and "graph_unavailable" in r["reasons"])
            or (section == "citations" and not r["report"]),
        }

    @app.post(base + "/reviews")
    def review(case: str, form: Review, actor=reviewer):
        return db.review(case, actor, form.model_dump())

    @app.post(base + "/evidence")
    def ingest(
        case: str,
        form: Evidence,
        actor=allow("ingest", "admin", *(("maya", "noah") if demo else ())),
    ):
        if actor in ("maya", "noah") and form.kind != "advance":
            raise HTTPException(403, "Ingestion role required")
        return db.ingest(case, actor, form.model_dump())

    @app.post(base + "/reassign/{reviewer_id}")
    def reassign(case: str, reviewer_id: Literal["maya", "noah"], form: Reasoned, actor=admin):
        with db.edit(case, actor, write=True) as d:
            if (
                not d.get("independent_of")
                or reviewer_id == d["independent_of"]
                or reviewer_id not in d["grants"]
            ):
                raise HTTPException(409, "Independent reviewer required")
            if reviewer_id in d["denied"]:
                d["denied"].remove(reviewer_id)
            d["assigned"] = reviewer_id
            db.record(d, actor, "restore_and_reassign", form.reason, assigned=reviewer_id)
            return db.summary(d)

    @app.post(base + "/restrict/{reviewer_id}")
    def restrict(case: str, reviewer_id: Literal["maya", "noah"], form: Reasoned, actor=admin):
        with db.edit(case, actor, write=True) as d:
            if reviewer_id not in d["denied"]:
                d["denied"].append(reviewer_id)
                if d["assigned"] == reviewer_id:
                    d["assigned"] = None
                db.record(d, actor, "restrict", form.reason)
            return {"restricted": True}

    @app.post(base + "/remove")
    def remove(case: str, form: Reasoned, actor=admin):
        return db.remove(case, form.reason)

    @app.get(base + "/errors")
    def queue(case: str, actor=reviewer):
        with db.edit(case, actor) as d:
            return d["errors"]

    @app.post(base + "/errors/{revision}")
    def adjudicate(case: str, revision: int, form: Decision, actor=reviewer):
        with db.edit(case, actor, write=True) as d:
            for item in d["errors"]:
                if item["review"] != revision:
                    continue
                if item["actor"] == actor:
                    raise HTTPException(403, "Separate reviewer required")
                if item["adjudicated"]:
                    raise HTTPException(409, "Already adjudicated")
                item.update(adjudicated=True, by=actor, confirmed=form.category, time=now())
                return item
            raise HTTPException(404, "Unavailable")

    dist = ROOT / "frontend/dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app
