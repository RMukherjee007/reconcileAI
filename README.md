# ReconcileAI

ReconcileAI helps a financial dispute reviewer reconstruct a payment, compare conflicting accounts and decide what evidence to request next. It combines a deterministic ledger with a LangGraph investigation workflow and a React workspace where reviewers can inspect the sources behind each finding.

**Synthetic data only.** A human owns the decision. The application cannot transfer funds, issue refunds or initiate chargebacks.

[Run locally](#run-locally) · [Explore a case](#explore-a-case) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Developer guides](#developer-guides)

![The ReconcileAI reviewer workspace showing a smartphone dispute, payment breakdown, cited findings and outstanding checks](docs/reviewer.png)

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

The diagram shows data dependencies. The planner selects eligible tools dynamically. The reviewer acts through the API after the investigation returns.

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

### Engineering checks

The [saved verification run](audit/verification.json) passed **417 Python tests**, including 17 cross-phase regressions. The [scenario catalogue](docs/SCENARIOS.md) tracks 280 functional scenarios and 20 research checks. These counts overlap with the tests. They measure scenario coverage, not statement or branch coverage.

Chrome checks cover eight case walkthroughs, desktop and narrow layouts, keyboard interaction, JSON export, replay, stale writes and the offline review form. To also open every tab and check finding links across all 45 synthetic cases, run `CHECK_ALL_CASES=1 npm --prefix frontend test` after building the client. The browser suite uses a temporary store. The [audit](audit/PHASES_1_TO_7.md) explains the failure cases that motivated the hardening work. Compare the [original observations](audit/observations.json) with the [post-fix results](audit/phase8.json).

### Offline research

The [population generator](simulator/population.py) creates a synthetic research cohort of 50,000 transactions, 2,000 disputes and 14,320 documents. The study reserves 100 blind packets for independent review and automatically scores 200 separate test disputes.

The [retrieval experiment](evaluation/research/arms.py) compares seven configurations. In the [equal-budget results](audit/verification.json), temporal graph retrieval recovered a larger share of evidence challenging the non-receipt complaint than hybrid search. It published 103 assertions. All 103 passed the synthetic support checks. This measures the assertions that survived verification. It does not establish that the system answered every case correctly.

The [queue experiments](evaluation/research/queue.py) compare logistic regression, random forest, XGBoost and three graph neural networks. The [text experiments](evaluation/research/text.py) compare zero-shot, few-shot and fine-tuned classification. These models remain offline. The default workflow retains deterministic investigation and human queue ownership.

**Independent human assessment is pending.** The [blind review kit](review/phase7/README.md) contains the rubric, frozen packets and instructions for recording disagreements. Synthetic results do not establish real-world dispute accuracy or financial impact.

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
