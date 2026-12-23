# ReconcileAI

[![GitHub Actions · ReconcileAI verification](https://github.com/RMukherjee007/reconcileAI/actions/workflows/phase1.yml/badge.svg?branch=main)](https://github.com/RMukherjee007/reconcileAI/actions/workflows/phase1.yml)

ReconcileAI helps a financial dispute reviewer reconstruct a payment, compare conflicting accounts and decide what evidence to request next. It combines a deterministic ledger with a LangGraph investigation workflow and a React workspace where reviewers can inspect the sources behind each finding.

**Synthetic data only.** A human owns the decision. The application cannot transfer funds, issue refunds or initiate chargebacks.

[Run locally](#run-locally) · [Explore a case](#explore-a-case) · [Architecture](#architecture) · [Testing](#testing-and-coverage) · [Performance](#performance-benchmarks) · [AI evaluation](#offline-ai-and-retrieval-results) · [Developer guides](#developer-guides)

## Editorial workspace

The screenshots show the same smartphone delivery dispute, **RA-4101**. Select either image to inspect the findings, payment flow and outstanding checks at full size.

| Light mode | Dark mode |
| :---: | :---: |
| [![Light mode showing the delivery findings and ₹35,000 unrefunded balance](docs/reviewer.png)](docs/reviewer.png) | [![Dark mode showing the same dispute, payment flow and required checks](docs/reviewer-dark.png)](docs/reviewer-dark.png) |

The workspace follows your system theme until you select the sun or moon in the top bar. Your browser remembers that choice.

## The problem

A customer reports that a ₹45,000 smartphone never arrived. The merchant points to a carrier scan and a refund. What does the evidence actually establish?

In the opening case, **RA-4101**, the ledger confirms a ₹10,000 settled refund. That leaves ₹35,000 of captured principal unrefunded. Whether the customer is entitled to further reimbursement is a separate question.

| Evidence | What the investigator can conclude | What remains open |
| --- | --- | --- |
| Payment and refund postings | ₹45,000 was captured and ₹10,000 was returned | Whether another credit has settled |
| Order and carrier scan | The recorded destinations differ | Whether the buyer authorized a redirect |
| Delivery records | No verified receipt was available at the cutoff | Who received the parcel |
| Invoice reference | An approved overlap signal links the reference to another case | Whether the issuer can confirm ownership |

The report calls for escalation. A later snapshot supplies a redirect and a receipt, resolving the delivery questions. The invoice still needs confirmation. Reviewers can trace why each finding changed and which source supported the change.

[Inspect the sample JSON export](examples/phase6/sample.json)

## Run locally

The default demo uses SQLite, a local evidence graph, rules-based retrieval and a scripted reporter. You can explore the review flow without API keys, model downloads or external database servers.

### Option A · Python and Node.js

Install Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and Node.js 24. Run these commands from the repository root on macOS or Linux.

```sh
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.server:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Open the [reviewer workspace](http://127.0.0.1:8000/) or [interactive API documentation](http://127.0.0.1:8000/docs). The first visit to an uninvestigated case starts its initial run. Review state persists under `.review-data/`. Set `REVIEW_DIR` to a new empty directory before starting the server to try a fresh session without deleting previous work.

### Option B · Docker Compose

```sh
docker compose up --build
```

Compose binds the service to localhost on port 8000 and stores review data in a named volume. Stop it with `docker compose down`. The image excludes model weights. The recorded verification run used the native setup above.

> Keep the demo on a trusted machine and bound to loopback. Anyone who can reach its demo session endpoint can switch between the two synthetic reviewer identities.

### Option C · Command-line example

For a quick look at a reference case without the web application, run the standard-library simulator from the project root.

```sh
python3 -m simulator MIX-01
```

## Explore a case

Use **Find a case** to select a scenario. Each case highlights a different reason an investigation might need human judgment.

| Case | Try this | Expected result |
| --- | --- | --- |
| RA-4101 · Smartphone delivery | Open the cited records, then select **Late evidence**, advance the snapshot and investigate again | Delivery findings change while the invoice ownership question remains |
| RA-4103 · Delayed carrier scan | Advance the snapshot and sort the timeline by recording time | A January 5 event becomes visible on January 10. It was unavailable to the January 8 investigation |
| RA-4111 · Invoice overlap | Compare the findings with their sources | Conflicting provenance and possible reuse appear separately |
| RA-4120 · Contested settlement | Open **Agent trace** | The verifier withholds a report containing an unsupported amount even though the critic approved it |
| RA-4122 · Policy change | Inspect the applicable receipt clause | Missing signed proof blocks acceptance |
| RA-4145 · Verified delivery | Request a second review as Maya, switch to Noah and review the case | The original reviewer cannot approve their own referral. History records both actors |

## Architecture

```mermaid
flowchart TD
    UI[React and TypeScript reviewer workspace] --> API[FastAPI]
    API --> Store[(Case state and checkpoints)]
    API --> Snapshot[Authorized case snapshot]
    Snapshot --> Plan[LangGraph planner]
    Plan --> Ledger[Transaction reconciliation]
    Plan --> Evidence[Evidence extraction and retrieval]
    Plan --> Policy[Policy selection]
    Evidence --> Graph[Evidence graph]
    Ledger --> Detector[Contradiction detector]
    Evidence --> Detector
    Graph --> Detector
    Policy --> Detector
    Detector --> Draft[Draft report]
    Draft --> Critic[Critic]
    Critic --> Verify[Source and ledger verification]
    Snapshot --> Verify
    Verify --> Review[Verified report or withheld status]
    Review --> UI
```

The diagram shows data dependencies across nine LangGraph stages and the surrounding review service. The planner selects eligible tools dynamically. The reviewer acts through the API after the investigation returns.

| Component | Responsibility |
| --- | --- |
| [FastAPI and review store](backend/reviews.py) | Authorize access, persist decisions, reject stale revisions, schedule projection updates and recover interrupted runs |
| [Ledger](backend/ledger.py) | Replay captures, settlements, refunds, reversals and chargebacks in integer minor units, preserving currency, payment leg and item allocations |
| [Documents](backend/documents.py) and [evidence](backend/evidence.py) | Version submissions, extract claims with source spans, identify uncertain content and preserve withdrawal history |
| [Graph and vector projections](backend/projections.py) | Use Neo4j for typed evidence relationships and embedded Qdrant for cosine retrieval over 384-dimensional MiniLM embeddings in the enhanced configuration |
| [Policy resolver](backend/policy.py) | Select eligible synthetic clauses by trigger date, scope, priority and supporting proof |
| [Contradiction detector](backend/contradictions.py) | Distinguish confirmed conflicts, possible conflicts, explained discrepancies, missing evidence and data-quality issues |
| [LangGraph workflow](backend/workflow.py) and [report verifier](backend/report_gate.py) | Coordinate five read-only tools, bound execution, check citations and replay ledger inputs before publishing |
| [Reviewer client](frontend/src/) | Display amounts, timeline, evidence graph, source references, agent trace and review history |

### What keeps a report trustworthy?

- **Point-in-time evidence.** The system distinguishes when an event occurred from when the investigator learned about it. A recording cutoff and stream sequence limit determine which records enter a snapshot.
- **Financial reconciliation.** Pending refunds and open chargebacks remain separate from settled refunds. Two ₹40,000 final credits against one ₹45,000 capture trigger escalation. The report exposes the excess for review.
- **Bounded execution.** Default workflow limits include 20 steps, 12 tool calls, 16,000 tokens, a 60-second deadline and two retries. A vector outage can trigger keyword retrieval. Missing required verification can withhold the report.
- **Recoverable decisions.** Request keys protect against duplicate submissions. Revision checks prevent stale writes. PostgreSQL mode stores checkpoints in the database so another session can resume the run.
- **Independent review.** A second-review assignment survives unchanged evidence updates. Revoking the assignee's access puts the referral on hold until an authorized administrator restores an eligible reviewer.

The [operations guide](docs/PHASE6.md) covers optional service configuration. Use the [current recovery guide](docs/PHASE8.md) for checkpoint storage, migrations, quarantine and reassignment.

## API overview

The application exposes 15 routes plus a demo-only session endpoint. The [API implementation](backend/api.py) defines the request schemas and authorization rules. In the table, `{case}` is a case ID such as `RA-4101`.

| Method and route | Purpose |
| --- | --- |
| `GET /api/cases` | List the caller's authorized queue |
| `GET /api/cases/{case}` | Read case state, evidence version, revision and investigation history |
| `POST /api/cases/{case}/investigations` | Start or replay an investigation using a request key and evidence version |
| `GET /api/cases/{case}/reports/{run}` | Fetch the current authorized report |
| `GET /api/cases/{case}/reports/{run}/{section}` | Inspect the timeline, graph, citations, trace or sanitized export |
| `POST /api/cases/{case}/evidence` | Submit or withdraw evidence with an authorized role, or advance a demo snapshot |
| `POST /api/cases/{case}/reviews` | Record a reasoned decision against a specific run and revision |

A **version** identifies the evidence snapshot. A **revision** tracks changes to the case, including human decisions. If another reviewer updates the case, a stale write receives HTTP 409. Fetch the current case before deciding again.

## Evaluation

The [measurement snapshot](audit/readme-metrics.json) covers [`fb0bbe7`](https://github.com/RMukherjee007/reconcileAI/commit/fb0bbe7bfd54eaa6c39770789926f1185b7b3ac0). The badge above tracks the latest workflow on `main`. The measurements below come from local runs with synthetic data.

### Testing and coverage

| Check | Verified result |
| --- | --- |
| [Full Python suite](evaluation/check.py) | **417/417 passed** in 74.783 seconds, including 400 discovery tests, 14 additional integration checks and 3 research checks |
| [Scenario catalogue](docs/SCENARIOS.md) | **300/300 passed** across 280 functional scenarios and 20 research checks |
| [Hardening regressions](tests/test_phase8.py) | 17 passed, included in the Python total |
| [Chrome walkthrough](frontend/verify.mjs) | All 45 demo cases opened with zero unresolved finding links. Eight focused workflows also cover review decisions, export, replay, stale writes and the offline form. Viewport widths tested were 1440 and 390 pixels. |

The catalogue maps scenarios to tests, so its counts overlap with the suite. **Backend code coverage** was measured separately with coverage.py 7.18.0 and branch tracking on the 400 discovery tests. The additional integration checks and the TypeScript client are outside that measurement.

| Metric | Covered | Total | Coverage |
| --- | ---: | ---: | ---: |
| Statements | 3,301 | 3,965 | 83.25346784363178% |
| Branches | 1,346 | 1,698 | 79.26972909305064% |
| Combined | 4,647 | 5,663 | 82.05897933957266% |

<details>
<summary>Reproduce coverage and the full case walkthrough</summary>

After installing the project dependencies and building the client, run these commands from the repository root. The temporary directory keeps the coverage dependency and output outside the project environment.

```sh
covdir=$(mktemp -d)
uv pip install --target "$covdir" coverage==7.18.0
(
  export PYTHONPATH="$covdir" COVERAGE_FILE="$covdir/.coverage"
  .venv/bin/python -m coverage run --branch --source=backend -m unittest discover
  .venv/bin/python -m coverage json -o "$covdir/coverage.json"
)
CHECK_ALL_CASES=1 npm --prefix frontend test
```

The browser suite uses a temporary store. The [audit](audit/PHASES_1_TO_7.md) explains the original failures. Compare the [original observations](audit/observations.json) with the [post-fix results](audit/phase8.json).

</details>

### Performance benchmarks

The local benchmark used FastAPI's in-process test client, PostgreSQL, Neo4j, embedded Qdrant, MiniLM hybrid retrieval and a scripted reporter. Each investigation used a fresh request key. These results exclude public network latency and generative model inference.

**Sequential latency.** After warming five cases and running the concurrency tests, 100 sequential investigations across RA-4104 through RA-4108 completed successfully.

| Mean | P50 | P95 | P99 |
| ---: | ---: | ---: | ---: |
| 119.89139959 ms | 79.870416 ms | 323.460583 ms | 338.345208 ms |

**Throughput.** Each client repeatedly investigated its own case for 10 seconds. Only requests completed inside the window count. The short samples describe local behavior under load and do not establish sustained capacity.

| Concurrent clients | Completed | Investigations per second | P95 latency |
| ---: | ---: | ---: | ---: |
| 1 | 86 | 8.6 | 227.105458 ms |
| 5 | 117 | 11.7 | 611.217417 ms |

<details>
<summary>Separate full-suite benchmark with stage timings</summary>

The [suite benchmark](evaluation/delivery.py) recorded 20 warm requests per configuration. Each entry is **P95 / P99 in milliseconds**. The P99 is the largest observation in each sample. Stage percentiles are computed independently and cannot be added to reconstruct total latency.

| Stage | 1 client | 5 clients |
| --- | ---: | ---: |
| Ledger | 0.116 / 0.121 | 0.189 / 0.248 |
| Graph | 9.384 / 11.198 | 7.015 / 7.173 |
| Retrieval | 5.012 / 5.114 | 5.175 / 5.293 |
| Metadata | 3.616 / 3.77 | 12.374 / 12.965 |
| Scripted reporter | 0.22 / 0.227 | 3.9 / 12.977 |
| Queue and HTTP | 6.632 / 6.748 | 22.683 / 31.542 |
| **Total investigation** | 70.714 / 72.782 | 366.921 / 374.423 |

End-to-end warm P50 was 53.259 ms with one client and 231.81 ms with five. The projection rebuild checks completed one request at 54.984 ms and five concurrent requests with a median of 290.688 ms. These samples are too small for reliable tail estimates.

</details>

### Offline AI and retrieval results

The [research cohort](evaluation/research/population.py) contains **50,000 transactions, 2,000 disputes, 14,320 documents and 18,542 observations** across 5,000 customers and 500 merchants. The experiment allocated 1,200 disputes to training, 300 to validation, 200 to calibration, 200 to automated testing and 100 to blind review.

The [seven-way comparison](evaluation/research/arms.py) evaluated 200 test disputes with three seeds per configuration. The table shows the equal-budget experiment. Counterevidence recall measures how much available evidence challenging the non-receipt complaint was retrieved.

| Configuration | Counterevidence recall | Published assertions across 600 trials |
| --- | ---: | ---: |
| R · Deterministic reference | 1.0 | 318 |
| A · Initial packet | 0.0 | 0 |
| B · Vector | 0.9133333333333333 | 67 |
| C · Hybrid | 0.86 | 67 |
| D · Graph | 0.86 | 67 |
| E · Temporal graph | 0.9766666666666667 | 103 |
| F · Temporal graph with critic | 0.9766666666666667 | 103 |

The deterministic reference can inspect all eligible evidence. Among the retrieval variants, **temporal graph retrieval improved counterevidence recall from 0.86 to 0.9766666666666667** over hybrid search. Its evidence recall was 0.8804166666666666, mean reciprocal rank was 0.925 and nDCG was 0.8629787451412515.

| Temporal graph result | Value |
| --- | --- |
| Alert precision / recall / F1 | 1.0 / 0.544973544973545 / 0.7054794520547946 |
| Unsupported assertions before verification | 346 of 449 |
| Unsupported assertions after verification | 0 of 103 |
| Citation precision / recall | 1.0 / 1.0 across 206 citation pairs |
| Selective accuracy / recommendation coverage | 1.0 / 0.17166666666666666 |

Only 103 of 600 trials produced a published recommendation. The remaining trials ended in abstention. The grounding scores apply to published assertions under the synthetic scoring rules.

The [queue experiments](evaluation/research/queue.py) evaluated logistic regression, random forest, XGBoost and three graph neural networks. Changing excluded metadata in 106 paired cases produced zero feature changes across the six-model check. The [text experiments](evaluation/research/text.py) compared zero-shot, four-shot and fine-tuned classification on six categories. These models remain offline.

**Independent human assessment is pending.** The [blind review kit](review/phase7/README.md) contains the rubric and frozen packets. All 20 policy scenarios passed, but independently labeled policy accuracy, human-rated faithfulness and real-world financial impact remain unmeasured.

## Run the checks

For focused regression tests after installing the locked dependencies, run the following from the repository root.

```sh
.venv/bin/python -m unittest tests.test_phase8
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

The full evaluation requires PostgreSQL server tools, Chrome, Node.js and local model assets. The first setup command downloads and verifies dependencies for the integration tests. See the [research environment notes](docs/PHASE7.md#reproduction) for platform-specific requirements.

```sh
.venv/bin/python -m evaluation.services
.venv/bin/python -m evaluation.check --full
npm --prefix frontend run build
npm --prefix frontend test
.venv/bin/python -m evaluation.phase8
```

The [GitHub Actions workflow](.github/workflows/phase1.yml) runs on pushes and pull requests. Generated reports stay under `reports/` locally. The repository includes selected sanitized examples and verification summaries.

## Developer guides

- [Architecture decisions](docs/ARCHITECTURE.md) and [design contracts](docs/DESIGN.md)
- [Ledger replay](docs/PHASE2.md) and [evidence processing](docs/PHASE3.md)
- [Policy and retrieval](docs/PHASE4.md) and [agent orchestration](docs/PHASE5.md)
- [Reviewer operations](docs/PHASE6.md) and [hardening and recovery](docs/PHASE8.md)
- [Evaluation protocol](docs/VALIDATION.md) and [research study](docs/PHASE7.md)
- [Original implementation plan](docs/IMPLEMENTATION_PLAN.md)
