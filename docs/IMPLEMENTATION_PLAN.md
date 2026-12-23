# ReconcileAI · Implementation plan

**Phase 8 hardening** · [Audit fixes, verification and recovery](../docs/PHASE8.md) · [Regression tests](../tests/test_phase8.py) · [Diagnostic results](../audit/phase8.json)

Use the Phase 8 instructions for the current review service and research measurements. Earlier phase reports describe historical runs.

**Phase 7 synthetic research completed** · [Technical report and reproduction](../docs/PHASE7.md) · [Review the 100 frozen cases](../review/phase7/index.html) · [Study results](../examples/phase7/results.json)

All 300 catalogue IDs have automated checks, including the 20 research audits. The research release remains pending independent human assessment. The learned models stay offline.

**Phase 6 implemented** · [Launch the review workspace and follow the demo](../docs/PHASE6.md). All 75 Phase 6 scenarios passed locally, with 280 of 280 functional catalogue IDs covered across test layers. [Workflow and verification guide](../docs/PHASE5.md) · [Policy, retrieval and comparison results](../docs/PHASE4.md) · [Evidence, graph and retrieval guide](../docs/PHASE3.md) · [Ledger results](../docs/PHASE2.md)

Build an investigation assistant that explains what was knowable at a given time, identifies conflicting claims, reconciles payments and prepares a cited case packet. Human reviewers own decisions. The first demonstration follows a ₹45,000 smartphone dispute through a late delivery correction and an authorized review.

| Planning document | Use it to |
|---|---|
| [Architecture decisions](../docs/ARCHITECTURE.md) | Apply module boundaries, financial transitions, authority and sufficiency matrices, traversal templates, provider contracts, performance budgets and the feedback process. |
| [Design and acceptance contracts](../docs/DESIGN.md) | Specify storage, money, timestamps, tooling, findings, report gates and reviewer actions. |
| [Edge-case catalogue](../docs/SCENARIOS.md) | Find 300 numbered scenarios in 12 suites, each with a fixture, expected behavior, work package and delivery scope. |
| [Test and research protocol](../docs/VALIDATION.md) | Convert scenarios into checks, define release criteria and compare seven experimental arms. |

## Run the reviewer workspace

Use Python with uv and Node 24. The standalone demo uses synthetic fixtures, a scripted reporter and local persistent SQLite storage.

```sh
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.server:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Open [ReconcileAI](http://127.0.0.1:8000/). Keep the demo on loopback. It includes two switchable reviewer identities. See the [recovery guide](../docs/PHASE6.md) and [example exports](../examples/phase6/).

## Run the reference cases

Use Python 3.11 or newer from this directory. The following commands require no third-party dependencies. The full database suite uses the locked virtual environment.

```sh
python3 -m simulator.phase4
python3 -m simulator.evidence
python3 -m simulator MIX-01
python3 -m simulator MIX-02
python3 -m simulator MIX-03
python3 -m simulator MIX-45
```

The Phase 4 example explains a disputed refund and shows why a corrected receipt still requires ledger review. The evidence example shows duplicate receipts, a cited discrepancy and its correction. The simulator prints JSON. Amounts are in paise. Use `--seed 42` to pin the default synthetic identifiers. MIX-02 uses fixed posting IDs. The other hand-authored cases vary their identifiers with the seed. The offline checker validates the catalogue and runs the reference tests plus domain and access checks. These tests do not certify end-to-end coverage.

| Case | Expected local result |
|---|---|
| MIX-01 | ₹45,000 captured, ₹10,000 refunded, ₹35,000 unrefunded. Escalate and request destination authorization and invoice issuer confirmation. |
| MIX-02 | ₹35,000 unrefunded with a separate ₹15,000 pending refund and ₹20,000 open chargeback. Escalate the overlap. |
| MIX-03 | Jan 8 lacks the scan. Jan 10 reveals a Jan 5 scan. Show a linked revision and request proof of receipt. |
| MIX-45 | Complete verified receipt with cited supporting evidence. Send to human review. |

### Verify Phases 1 through 7

With uv, curl and PostgreSQL server utilities installed, run the following from the workspace root.

```sh
uv sync --locked
.venv/bin/python -m evaluation.services
.venv/bin/python -m evaluation.check
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m evaluation.check --full
```

The setup command downloads and verifies local assets on first use. The full run audits 50,000 transaction histories, 2,000 disputes and 14,303 synthetic documents. It exercises disposable PostgreSQL and Neo4j databases, local MiniLM, embedded Qdrant, LangGraph, MCP and a local SmolLM2 report model, then trains and evaluates the Phase 7 research models and writes `reports/phase7.json`. [Phase 1 guide](../docs/PHASE1.md) describes the roles, files and limits.

Run `.venv/bin/python -m simulator.agents` for the scripted Phase 5 case. Add `--local` to have the offline model order the report. Both modes use the same independent checks before returning a draft.

**Current boundary.** The [ledger](../backend/ledger.py) supports multiple currencies, payment legs, allocations, corrections and historical replay. The [lifecycle validator](../backend/lifecycle.py) checks ordered financial transitions. The [reference investigator](../backend/investigations.py) consumes single-order, INR opening postings under [synthetic policy V1](../backend/requirements.py). [PostgreSQL reads](../backend/storage.py) are permission-filtered. The standalone reference CLI uses a trusted local harness. The offline simulator and scoring files are accessible to their local developer account. Use synthetic data only.

## 1. Scope and delivery strategy

Assume one developer at 15–20 hours per week, local infrastructure, synthetic policies, synthetic records and no paid services by default. Start with physical goods, item-not-received claims, refund reconciliation and a single currency. Support approved cross-case reuse signals from synthetic records. Hand off unsupported categories explicitly. Expand to all catalogue cases in the full build. Real customer records, live financial actions, external deployment and reinforcement learning are outside this plan.

**Demo milestone.** Run one end-to-end workflow with 57 selected acceptance scenarios. Use a small known dataset, controlled document fixtures, a real local model for the report path, rules and vector baselines, time-filtered graph retrieval, a critic and a minimal review interface. Script faults and use pre-extracted spans where needed. Label every simulated component. Numeric confidence and production-readiness claims are out of scope for the demo.

**Full functional milestone.** Complete the remaining 223 non-ML scenarios for 280 total. Add document processing, full policy and payment lifecycles, robust graph and agent failure handling, all five dashboard views and verified recovery. Keep human review mandatory.

**Research milestone.** Complete 20 ML and research checks for 300 total. Build the separate population benchmark, train and compare models, perform ablations, document error cases and publish a local reproducibility bundle. Research claims depend on measured results.

### Effort budget

These are planning ranges for one developer, including implementation, fixtures, tests and documentation. The second column of hours is incremental. Reestimate after the ledger and first working investigation. Model runtime, GPU availability and outside review may add calendar time.

| Work package | Demo hours | Additional hours through research | Suites owned |
|---|---:|---:|---|
| WP1 · Contracts, simulator and isolation | 8–12 | 10–16 | Shared by every suite |
| WP2 · Financial ledger and historical replay | 16–22 | 22–34 | FIN, TIM |
| WP3 · Evidence and graph | 14–20 | 28–44 | DOC, ENT |
| WP4 · Policy, retrieval and contradictions | 16–22 | 24–40 | POL, CON |
| WP5 · Agents and verification | 14–20 | 24–38 | AGT, SAF |
| WP6 · Review, recovery and end-to-end integration | 22–34 | 42–64 | OPS, REV, MIX |
| WP7 · Evaluation, model training and research | Included in early fixture design | 65–99 | ML |
| **Total** | **90–130** | **215–335** | **300 scenarios** |

The first demo is roughly **5–9 weeks** at the assumed availability. The full plan is **305–465 hours**, roughly **16–31 weeks** including the demo. The original five-to-seven-week estimate fits a focused demo at a favorable pace. If time gets tight, defer UI polish, additional model families and secondary service integrations. Keep the accounting, temporal visibility, authorization and citation gates.

### Build sequence

Work through WP1–WP6 once for the Demo rows, then extend each package to its Full rows. Build the evaluation harness from WP1. Start WP7 training only after the data and split audits. Each package owns its tests, even where another component must also change. Use a modular monolith and apply the [architecture decisions](../docs/ARCHITECTURE.md) as the implementation contract. Introduce provider interfaces at first use and measure local hardware before choosing models.

| Illustrative demo week | Deliverable to inspect |
|---|---|
| 1 | Hand-authored reference cases, synthetic policy, visibility rules, split between truth and evidence, first ledger slice |
| 2 | Correct balances, duplicate handling, revision snapshots and Jan 8 versus Jan 10 replay |
| 3 | Ingested documents, source-linked claims and a permission-filtered case graph |
| 4 | Rules and vector baselines, temporal graph retrieval, policy selection and paired benign controls |
| 5 | Bounded workflow, tool restrictions, critic and independent verification |
| 6 | Reviewer screen, correction replay, signed-off review history and explicit failure states |
| 7 | Demo regression run, baseline comparison, walkthrough and documented gaps |

Weeks are illustrative. Use the test gates below to decide readiness. If a package slips, preserve its exit criteria and move the demo date.

## 2. Implementation work packages

### WP1 · Contracts, isolation and deterministic simulation

**Depends on** the synthetic scope above. **Unlocks** every implementation stream.

1. Define the case packet, permitted actions, event vocabulary, review states and independent expected results. Write the worked smartphone case, the late-evidence replay and the clean control first.
2. Plan a Python package split into domain rules, ingestion, persistence, retrieval, workflows, API, simulation and offline evaluation. Add a separate React client later. Set up typed schemas, migrations, disposable test services, formatting, CI and version manifests.
3. Establish distinct runtime, ingestion, evaluator and reviewer roles. Default to no access outside the authorized case. Start with a local allowlist and synthetic identities. Define denial, removal and redaction tests before exposing data.
4. Build a seeded event generator, document renderer and fault scheduler. Store hidden truth separately before rendering observable evidence. Add a manifest checker mapping each scenario ID to fixtures, assertions and execution status.
5. Define independent review labels, the synthetic policy V1 and test splits before retrieval work. Capture dataset seed, schema, source lineage and tool configuration.
6. Before migrations, convert the documented lifecycle, authority and evidence matrices into typed transition and requirement tables. Test unsupported transitions, coverage gaps and ambiguous sources independently of persistence.

**Exit** · Regeneration reproduces the same fixture manifest. The runtime cannot read evaluator labels. A clean case, ambiguous case and late correction have independently specified expected outputs. A future-only event cannot alter the earlier permitted input set.

### WP2 · Ledger and point-in-time replay

**Depends on** WP1 event schema. **Suites** · [FIN](../docs/SCENARIOS.md#fin) and [TIM](../docs/SCENARIOS.md#tim), 15 demo and 45 additional.

1. Create canonical event, receipt, allocation, dispute-line, correction and projection-job storage. Enforce scoped keys, payload comparison and transactional outbox writes.
2. Implement snapshot visibility and revision selection before calculating balances. Handle precision, time zones, ties, scheduling and untrusted timestamps.
3. Build deterministic payment, refund, reversal and chargeback reducers. Test missing parents, duplicate delivery, conflicting states and corrections. Expose line-level totals and unresolved amounts to read-only tools.
4. Extend to split funding, currencies, fees, partial returns, subscriptions, replacements and all secondary states. Add property tests for replay order, duplicates and conservation of amounts.

**Exit** · Hand calculations match the ledger. MIX-02 reports ₹35,000 unrefunded separately from pending and open exposure. Jan 8 replay cannot see Jan 10 evidence. No model is required to verify money or time.

### WP3 · Evidence, matching and graph projections

**Depends on** WP1 and WP2 visibility contracts. **Suites** · [DOC](../docs/SCENARIOS.md#doc) and [ENT](../docs/SCENARIOS.md#ent), 8 demo and 42 additional.

1. Accept synthetic text, receipts and extracted fixtures. Version every artifact, track original source spans and distinguish independent evidence from repeated copies.
2. Extract typed claims and normalize identifiers, amounts and times. Surface OCR uncertainty. Expand to PDF extraction with PyMuPDF, OCR, mixed languages, poor scans, corrupted files, withdrawals and inaccessible media.
3. Resolve strongly identified entities and represent candidate relationships separately. Apply the six task-specific traversal templates, per-query budgets and permission-filtered reuse signals. Measure deeper path recall against a two-hop baseline.
4. Project approved records into Neo4j and embed eligible spans using Sentence Transformers. Use local exact search first, then Qdrant with version-aware filtering. Test reindex, corrections, stale graphs and access changes.

**Exit** · Each returned claim resolves to a permitted source version. A shared address does not merge customers. Invoice reuse across issuers and authorized reuse across cases yield different outcomes. Rebuilds reconcile with the canonical store.

### WP4 · Policy, retrieval and contradiction detection

**Depends on** WP2 and WP3. **Suites** · [POL](../docs/SCENARIOS.md#pol) and [CON](../docs/SCENARIOS.md#con), 11 demo and 39 additional.

1. Author versioned synthetic clauses with explicit triggers and exceptions. Implement deterministic eligibility, priority and deadline tests before semantic search.
2. Build a deterministic SQL/rules reference, a vector baseline and a time-aware graph retriever over the same authorized evidence. Add hybrid keyword retrieval, graph-only comparison and reranking for the full study.
3. Normalize comparable claims and run ledger, time, identity, delivery and cross-case checks. Add semantic comparisons with attributed excerpts. Retrieve counterevidence for every potential conflict.
4. Classify findings using the five states in the design. Deduplicate by subject, predicate, time and supporting source set. Preserve both sides and explain resolutions.

**Exit** · Contradiction and legitimate-control pairs produce distinguishable outcomes. An ineligible high-similarity clause cannot override the applicable version. Measure evidence recall on frozen fixtures before adding agents.

### WP5 · Bounded orchestration and verification

**Depends on** WP4 typed outputs. **Suites** · [AGT](../docs/SCENARIOS.md#agt) and [SAF](../docs/SCENARIOS.md#saf), 8 demo and 37 additional.

1. Implement a typed workflow with explicit required branches, guarded read-only tools and deterministic aggregation. Use scripted responses to exercise all failure paths before connecting a local model.
2. Add LangGraph orchestration for evidence, transactions, graph, policy, contradiction detection, critic and reporting. Use deterministic functions for arithmetic and applicability. Introduce scoped MCP adapters in the full build. Propagate the overall deadline, reserve verification time and record the reproducibility manifest.
3. Enforce budgets, stop conditions, checkpoint recovery, idempotent retries and cancellation. Test malformed responses, disagreement, stale outputs and embedded document instructions.
4. Verify the final draft independently against source spans, ledger totals, eligible clauses, permission scope and branch completion. Fall back to a safe status report whenever required verification fails.

**Exit** · An invented citation cannot survive critic approval. A failed required tool never produces a merits recommendation. A complete but inconclusive case can abstain. Denied operations expose no foreign data and produce no financial side effects.

### WP6 · Human review, reliability and integrated delivery

**Depends on** WP1–WP5. **Suites** · [OPS](../docs/SCENARIOS.md#ops), [REV](../docs/SCENARIOS.md#rev) and [MIX](../docs/SCENARIOS.md#mix), 15 demo and 60 additional.

1. Expose case, investigation, report, timeline and review operations through FastAPI. Add optimistic concurrency, scoped request keys and version-based review actions.
2. Build a React and TypeScript case view with amount breakdown, chronology, cited findings, uncertainty, evidence requests and overrides. Add the Cytoscape.js graph, trace, benchmark comparisons and accessible tabular alternatives.
3. Implement late evidence, second review, rejection, override, reopening, removal and replay. Require reasons and maintain authorized history. Demonstrate stale report acceptance being blocked. Collect adjudicated error categories for offline review. Benchmark the provisional P95 targets under one and five concurrent investigations.
4. Exercise unavailable services, outbox retries, job restarts, stale caches, model changes, redaction and deletion propagation. Add Docker packaging, sanitized metrics, health checks and a local recovery guide. Introduce Redis, Prometheus and Grafana only where needed for caching or measurement.
5. Run combined scenarios through the API and selected UI paths. Export a sanitized sample report, suite manifest, demo guide and reproducible configuration.

**Exit** · Demonstrate the 57-case milestone first. Complete 280 functional cases before declaring functional coverage. Show recovery after interrupted processing and prove stale or unauthorized results cannot be displayed.

### WP7 · Research, graph learning and NLP

**Depends on** stable WP1 labels, WP2 snapshots, WP3 projections, WP4 baselines and WP5–WP6 run records. **Suite** · [ML](../docs/SCENARIOS.md#ml), 20 additional.

1. Expand the simulator to the proposed population, audit partitions and manually review the frozen sample. Record model, prompt, seed and dataset versions with MLflow or equivalent local manifests.
2. Run reference R and experiments A–F under the [research protocol](../docs/VALIDATION.md). Separate equal-budget and best-configuration comparisons. Isolate entity, retrieval and extraction errors with paired controls. Evaluate quality, coverage, cost, latency, failure rate and paired uncertainty. Retain unsuccessful runs.
3. Compare zero-shot, few-shot and Hugging Face encoder fine-tuning. Compare queue-priority baselines with PyTorch Geometric models. Evaluate cold-start behavior, calibration, drift, fairness controls and label leakage before exposing scores.
4. Run ablations, analyze negative results, identify the simplest justified architecture and document limitations. Deliver a technical report, reproducibility instructions and measured portfolio statements.

**Exit** · All 300 requirements are accounted for under the validation gates. Results distinguish synthetic findings from real-world claims. Unsupported models stay offline. Optional LoRA, additional graph architectures and longer research studies are estimated separately if pursued beyond the core comparisons.

## 3. Dependencies and fallback decisions

| Risk or signal | Planned response |
|---|---|
| Model or GPU unavailable | Continue scripted workflow and deterministic tests. Keep real-model demonstration and training gates open until measured. |
| Too few independent positive labels | Report counts, expand independently generated cases and withhold performance claims for unsupported slices. |
| Synthetic templates dominate scores | Introduce independently authored and unseen-template controls before further tuning. |
| Additional retrieval or agent cost has no measured benefit | Keep the simpler measured option and report the result. |
| Graph or search projection is stale | Use verified restricted fallback or withhold affected claims. Never silently mix snapshots. |
| Deadline pressure | Preserve the 57-case demo scope and publish omissions explicitly. Any further scope reduction requires a revised milestone. |

## 4. Phase 7 handoff

The [foundation](../docs/PHASE1.md), [ledger](../docs/PHASE2.md), [evidence pipeline](../docs/PHASE3.md), [policy and contradiction checks](../docs/PHASE4.md) and [bounded workflow](../docs/PHASE5.md) have local implementations. The [Phase 6 workspace](../docs/PHASE6.md) connects their results to the reviewer API, controls for concurrent reviews, a React client and recovery checks. The 45 MIX cases exercise the API. Five also have browser coverage. The [research suite](../tests/test_research.py) covers the final 20 ML audits. Run `.venv/bin/python -m evaluation.research` for the separate offline study. The [review kit](../review/phase7/README.md) contains the remaining human assessment work.
