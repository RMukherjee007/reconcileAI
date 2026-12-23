"""Aggregate-only exports. Timings include the local HTTP application and serialization."""

import json
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from threading import Barrier
from time import perf_counter
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.api import create_app, sample

MEASUREMENTS = []
TARGETS = {"metadata": 300, "ledger": 500, "graph": 1000, "retrieval": 2000, "total": 60000}


def measure(store):
    def group(concurrency, rounds, cache):
        barrier = Barrier(concurrency)

        def work(n):
            with TestClient(
                create_app(store, tokens={"bench": "maya"}),
                headers={"Authorization": "Bearer bench"},
            ) as c:
                path = f"/api/cases/RA-{4104 + n % concurrency}"
                barrier.wait(timeout=60)
                start = perf_counter()
                detail = c.get(path)
                detail.raise_for_status()
                meta = 1000 * (perf_counter() - start)
                start = perf_counter()
                response = c.post(
                    path + "/investigations",
                    json={"version": detail.json()["version"], "key": uuid4().hex},
                )
                total = 1000 * (perf_counter() - start)
                response.raise_for_status()
                r = response.json()["result"]
                assert r["retrieval"] == "hybrid" and r["execution"] == "completed"
                inner = r["timing_ms"]
                return {
                    **inner,
                    "metadata": meta,
                    "total": total,
                    "model": 1000 * r["usage"]["model_time"],
                    "queue_and_http": max(0, total - inner["total"]),
                    "tokens": r["usage"]["tokens"],
                    "cost": r["usage"]["cost"],
                }

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            rows = list(pool.map(work, range(rounds * concurrency)))

        def quantile(q):
            return {
                k: round(sorted(r[k] for r in rows)[ceil(len(rows) * q) - 1], 3) for k in rows[0]
            }

        p95 = quantile(0.95)
        return {
            "concurrency": concurrency,
            "cache": cache,
            "attempts": len(rows),
            "completed": len(rows),
            "p50": quantile(0.5),
            "p95": p95,
            "p99": quantile(0.99),
            "within_budget": {k: p95[k] <= v for k, v in TARGETS.items()},
        }

    MEASUREMENTS.clear()
    for workers in (1, 5):
        for n in range(workers):
            with store.edit(f"RA-{4104 + n}", write=True) as d:
                d["effects"].clear()
        MEASUREMENTS.append(group(workers, 1, "rebuild"))
        MEASUREMENTS.append(group(workers, 20 // workers, "warm"))


def export(report, folder):
    def write(name, data):
        (folder / (name + ".json")).write_text(json.dumps(data, indent=2) + "\n")

    app = create_app(tokens={"demo": "maya"})
    with TestClient(app, headers={"Authorization": "Bearer demo"}) as client:
        r = client.post("/api/cases/RA-4101/investigations", json={"version": 1, "key": "sample"})
        r.raise_for_status()
        write("sample", sample(r.json()["result"]))
    app.state.store.close()
    data = report["retrieval"]
    write(
        "benchmark",
        {
            "quality": {k: m["summary"] for k, m in data["modes"].items()},
            "k": data["k"],
            "queries": len(data["modes"]["rules"]["queries"]),
            "latency": MEASUREMENTS,
            "targets": TARGETS,
            "provider": "scripted-v1",
            "timestamp": report["timestamp"],
        },
    )
    write(
        "suite",
        {
            k: report[k]
            for k in (
                "timestamp",
                "tests_run",
                "functional_checks",
                "catalogue_checks",
                "research_checks",
                "research_release",
                "demo_checks",
                "delivery_checks",
                "runtime_digest",
                "lock_digest",
                "seed",
                "scenarios",
            )
        },
    )
