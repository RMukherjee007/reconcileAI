# Phase 6 · Review workspace and recovery guide

[Plan](../README.md) · [Operations](SCENARIOS.md#ops) · [Human review](SCENARIOS.md#rev) · [Combined cases](SCENARIOS.md#mix) · [API](../backend/api.py)

## Start locally

Use synthetic data only. The demo issues two reviewer sessions to any browser with access to its loopback address. Keep it on a trusted machine. Neither the API nor the UI can move money. The independent verification step can withhold a report even if the critic approves it.

Run from the project root with uv and Node 24.

```sh
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.server:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Open [the workspace](http://127.0.0.1:8000/) or [the API schemas](http://127.0.0.1:8000/docs). The first visit to an uninvestigated case starts its initial run. Review state and checkpoints persist under `.review-data/`. To try a fresh exercise without modifying existing records, use a new empty `REVIEW_DIR` with the default SQLite configuration.

Docker users can run `docker compose up --build` and stop with `docker compose down`. Compose binds port 8000 on IPv4 loopback, serves the built client and keeps the working database in a named volume. It includes the saved synthetic benchmark. The Docker image does not bundle model weights. The Docker and hosted CI paths still need execution on a suitable host.

## Five-case walkthrough

The numeric suffix of RA-41xx identifies MIX-xx. Find a case searches both title and ID. Only the authorised queue is returned. The sidebar links directly to the five walkthrough cases.

1. **RA-4101** shows ₹45,000 captured, ₹10,000 settled and ₹35,000 unrefunded. Inspect the two cited destination records, the invoice overlap and the missing receipt. Use Request evidence and record a reason. Accept stays disabled while checks remain. Choose Late evidence, advance the snapshot, then Investigate. The redirect and receipt address delivery questions. Invoice ownership still needs confirmation.
2. **RA-4103** initially requests proof on January 8. Open it in two tabs. Leave a review form open in one and advance the snapshot in the other. A stale submit gets HTTP 409. The browser also clears the prior report on its next refresh or focus check. Investigate the new snapshot, then sort Timeline by recording time. The January 5 confirmation arrived January 10. The reference CLI demonstrates a scan alone. This service fixture includes separate receipt confirmation.
3. **RA-4104** shows why a gift address and an authorized recipient can differ. Override with a reason. History retains the decision. A separate reviewer can adjudicate the error category for offline analysis.
4. **RA-4120** injects an unsupported amount and a permissive critic. Inspect Agent trace and the conflicting records. The report is withheld. No verified balance or automated instruction is presented.
5. **RA-4145** is the clean control. Request a second review. Switch from Maya to Noah with the profile selector, inspect the context, accept and then reopen with a rationale. History shows the versions and both reviewers. Replay compares the current configuration with the original.

The graph table includes the same record identifiers, source and strength as its visualization. The timeline date filter narrows the visible records by recording date. It does not recompute the report. The export button downloads a summary that omits source bodies, actor names, case identifiers, traces and internal manifests.

## Service contracts

[Store](../backend/reviews.py) holds one transactional record per synthetic case. PostgreSQL uses a row lock for mutations. The standalone demo uses SQLite with immediate write transactions. A separate SQLite journal persists validated workflow checkpoints. Use one worker and a durable state directory. These stores are designed for a local exercise. The project has no production identity provider or distributed worker coordination.

| Operation | Contract |
|---|---|
| GET /api/cases and /api/cases/{case} | Reviewers can list authorized metadata, run lineage, status, revision, assignment and decision history. |
| POST /api/cases/{case}/investigations | Send key and evidence version. Add replay with the prior run ID to compare compatible inputs. Keys are scoped to actor and case. A completed retry returns the committed run. |
| GET /api/cases/{case}/reports/{run} | A fresh read checks access, active run, configuration and evidence version. Append /timeline, /graph, /citations or /trace for offset and limit paging. Append /export for the sanitized summary. |
| POST /api/cases/{case}/reviews | Send run, expected revision, action and reason. Evidence requests require missing items. Overrides require a supported replacement. Final decisions require reopening before reinvestigation. |
| POST /api/cases/{case}/evidence | Ingestion or admin credentials allow submit and withdraw for versioned text evidence. Send key, revision, reason and a ref beginning with upload-. Supply body when submitting. Advance applies the next synthetic intervention. Demo reviewers can only advance. |
| POST /api/cases/{case}/restrict/{reviewer_id} or /remove | Admin only. Restrict denies that reviewer. Remove persists a case tombstone before purging source data, reports, checkpoints and projections. |
| GET /api/cases/{case}/errors and POST /api/cases/{case}/errors/{revision} | A reviewer other than the submitter adjudicates a category once. No feedback enters training automatically. |
| GET /api/benchmark, /api/health and /metrics | Research users and synthetic demo reviewers see aggregates. Health probes the case store. Admin metrics return aggregate process counters. |

The API factory defaults to no credentials and no bootstrap endpoint. Its explicit token mapping assigns principals. The demo server additionally accepts optional environment variables `REVIEW_INGEST_TOKEN`, `REVIEW_ADMIN_TOKEN` and `REVIEW_RESEARCH_TOKEN`. Use distinct values, supply them as bearer credentials and keep them outside the workspace. Credentials, access logs and raw evidence are excluded from benchmark exports. Reviewer rationale has pattern-based redaction. Avoid personal or confidential information in any field.

## Storage and recovery

The default demo runs a scripted reporter, local evidence graph and deterministic retrieval. Set `REVIEW_DSN` for a dedicated PostgreSQL database whose role can create and update the review table. After the asset setup below, set `REVIEW_NEO4J_URI`, `REVIEW_NEO4J_USER` and `REVIEW_NEO4J_PASSWORD` together for a dedicated local Neo4j database with embedded Qdrant and offline MiniLM. The synthetic review table is separate from the earlier ingestion schemas. The full suite uses disposable databases and real projections. In-memory vector indexes rebuild on demand. Benchmark figures refer to the saved evaluation run.

| Symptom | Recovery and verification |
|---|---|
| Metadata or health returns 503 | Restore database availability, restart the single worker with the same state directory and probe health. Retry the same investigation key and version. Inspect History for a single committed result. |
| Interrupted job | Restart and resubmit the same scoped request. Only compatible checkpoints resume. A changed configuration requires a linked fresh run. Superseded reports return 409. |
| Pending projection | Evidence and outbox tasks commit together. Restore the affected service and restart or reinvestigate to drain pending tasks. Compare projection versions with the case version. A stale graph is rebuilt from the canonical snapshot. Unavailable vectors can fall back to labeled keyword retrieval. |
| Missing or revoked evidence | Expect 403 or 410 for restricted reads. Resolve the access issue before retrying. Deletion blocks reads first. Restart to finish pending cleanup. Withdrawal removes prior upload bodies and invalidates dependent reports. |
| Restoring files | Stop serving, restore the case database and checkpoint journal together in isolation, apply all newer restrictions and tombstones from the authoritative record, then replay the outbox. Verify removed IDs cannot be fetched or replayed before reconnecting clients. Keep an older backup offline if newer deletion records cannot be recovered. |

Logical deletion covers application-visible data and derived state. Physical erasure from backups and disk pages is outside this prototype. Browser polling runs every four seconds and on focus. Server authorization is checked per request. Sensitive data already read by a user cannot be recalled.

## Verification and exports

Install PostgreSQL server tools, curl and Chrome. The asset setup downloads the pinned local models and test services. Set `CHROME_PATH` if Chrome is installed outside the usual macOS or Linux location.

```sh
.venv/bin/python -m evaluation.services
.venv/bin/python -m evaluation.check
.venv/bin/python -m evaluation.check --full
npm --prefix frontend test
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

The checker runs the 57 demo IDs first. It then maps all 280 non-ML IDs to required assertions. Every linked check must pass. Earlier phases supply reference, domain, workflow and safety tests. All 45 combined investigations use the FastAPI test client. The [browser suite](../frontend/verify.mjs) exercises five combined scenarios at desktop and narrow viewport sizes. The remaining 20 ML scenarios belong to Phase 7.

The [delivery tests](../tests/test_delivery.py) use injected interruptions, provider faults, rate limits, OCR failure states and service outages. [Integration tests](../evaluation/delivery_checks.py) exercise actual PostgreSQL disconnection, a stale Neo4j manifest, Qdrant reindexing, deletion and outbox recovery. The offline language model runs separately from the scripted API benchmark.

| Generated artifact | Contents |
|---|---|
| reports/unit.json and reports/phase6.json | Fast and full results, scenario IDs, linked checks, versions, model measurements and test outcomes |
| reports/suite.json | Reproducible scenario manifest and digest information |
| reports/sample.json | Sanitized phone dispute report in minor currency units |
| reports/benchmark.json | Per-method retrieval quality and local latency distributions |
| reports/browser.json | Chrome version, selected case IDs and viewport checks |

The [checked-in example exports](../examples/phase6/) are snapshots. The benchmark uses the FastAPI test transport with local PostgreSQL, Neo4j and hybrid retrieval. It measures one rebuild batch and 20 warm investigations per concurrency setting. P95 uses the nearest rank. Total includes application handling and serialization. Queue and HTTP overhead are estimated together. The rebuild batch uses already loaded model weights. Its one or five samples cannot establish a stable tail estimate. Local measurements do not predict hosted latency or establish production readiness.

## Local verification record

All 374 Python tests in the full run passed with no skips. The 57 demo IDs and the complete 280 non-ML IDs passed at their respective test layers. Phase 6 contributed 15 operations cases, 15 human review cases and 45 combined investigations. The separate Chrome run passed all five walkthrough paths.

| Warm concurrency | Completed | Metadata P95 | Reconciliation P95 | Graph P95 | Hybrid search P95 | Total P95 |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 20/20 | 2.959 ms | 0.096 ms | 7.759 ms | 4.876 ms | 51.992 ms |
| 5 | 20/20 | 10.371 ms | 0.141 ms | 5.284 ms | 4.623 ms | 310.246 ms |

All five provisional budgets were met on this workload. Stage timings exclude time waiting for the shared store lock. Total time includes that contention. See [the measured distributions](../examples/phase6/benchmark.json), [sanitized phone case](../examples/phase6/sample.json) and [suite manifest](../examples/phase6/suite.json).
