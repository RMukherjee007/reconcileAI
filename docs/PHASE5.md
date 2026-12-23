# Phase 5 · Bounded investigations and independent verification

[Plan](../README.md) · [Agent scenarios](SCENARIOS.md#agt) · [Safety scenarios](SCENARIOS.md#saf) · [Phase 4 inputs](PHASE4.md)

## Run a case

Use Python 3.11 or newer with uv. The full verification suite also needs curl and PostgreSQL server tools on the path. The first setup downloads public dependencies and pinned model assets. Use synthetic inputs only.

```sh
uv sync --locked
.venv/bin/python -m evaluation.services
.venv/bin/python -m simulator.agents
.venv/bin/python -m simulator.agents --local
```

The [example](../simulator/agents.py) compares a merchant receipt claiming ₹20,000 against a booked ₹10,000 refund. The workflow leaves ₹35,000 unrefunded and shows a ₹15,000 pending refund and an open ₹20,000 chargeback separately. The correct outcome is completed execution, escalation and pending human review. Neither mode has a payment interface.

The default provider is scripted. The [offline provider](../backend/local_report.py) uses SmolLM2-135M-Instruct on CPU with a pinned revision and local safetensors. It selects up to four priority sentences from the first twelve eligible lines through constrained decoding. Remaining lines stay in the report. The disposition stays first. A model can order supported content but cannot change the amounts, add a clause, edit a finding or remove a warning. No hosted inference, paid calls or free-form narrative are enabled.

## What runs

1. The service binds an authenticated actor, access revision, case, cutoff, committed evidence and ledger marks, verified mappings and policy inputs. [BoundTools](../backend/agent_tools.py) rechecks the scope before serving a cached result. Cache keys include the snapshot, permissions, tool, enrichment setting and limit. Use `bind_review` with a Phase 3 database review and trusted items for PostgreSQL-backed execution. A supplied Phase 4 query enables reranking through the scoped index.
2. The [LangGraph workflow](../backend/workflow.py) validates dependencies before dispatch. It schedules evidence, transaction, graph, policy and detector branches in a deterministic sequence. The planner can choose only ready tasks. The graph can be optional for a run. A reported optional timeout removes its output and dependent overlap claims, and reduced coverage appears in the report.
3. The [MCP adapter](../backend/agent_tools.py) offers the same five fixed reads. Each accepts an optional integer limit of 1–100. No actor, case, arbitrary query language, URL or write argument is supported. Protocol tests use the MCP SDK's connected in-memory client and server. The default worker calls the same reads directly. No public server is started.
4. The report worker prepares a restricted draft. Required spans precede optional spans. Omission counts and uncertainty are mandatory. The critic challenges differences against the deterministic packet and has one revision opportunity. An independent [report gate](../backend/report_gate.py) reloads the authorized snapshot, bypasses cached branch outputs, rechecks required branches, verifies source versions and offsets, checks ledger citations and net arithmetic, and compares the complete draft against the regenerated facts. It checks permissions again before the terminal write.
5. A completed case may escalate or request more evidence. Failed required work yields a status without a report. Revocation yields no report, trace or manifest. Model notes are removed before display, export or checkpointing. Citation and source handles are opaque. The authorized worker retains the underlying evidence. Numeric model confidence is omitted.

## Budgets and recovery

| Control | Default behavior |
|---|---|
| Workflow | At most 20 transitions and 12 branch calls, including retries |
| Time | 60 seconds from execution start with two seconds reserved for verification. Model time also has a 60-second ceiling inside that deadline |
| Generation | 16,000 total tokens, one schema repair and one critic revision. The scripted adapter uses a conservative byte-based estimate |
| Retries | At most two transient read retries with bounded backoff. The original deadline and counters survive recovery |
| Context | 24 evidence pointers by default, with a 100-row read ceiling. Any incomplete required non-evidence branch blocks publication |
| Spending | Zero by default. Paid providers are disabled |
| Cancellation | Terminal cancellation wins over late commits. Workers check the stop signal. An already running native operation may finish in the background, and its late result cannot publish |

The [journal](../backend/run_store.py) uses SQLite with conditional writes against the run version and terminal state. A run key is scoped to the actor. The manifest binds it to the source digest, permissions, snapshot, model, graph and configuration. Reusing a key with changed scope fails closed. Concurrent retries can return an existing result or a concurrent-attempt status. Only one terminal report is stored.

The default journal is in memory. For restart recovery pass a persistent `Journal(path)` to `Workflow`, close it after use, and reopen that path with the same run key and configuration. Only validated branch outputs and a safe permutation of existing draft lines are reusable. Recovery rechecks access and continues within the original deadline. Use a private local directory. Checkpoints contain structured synthetic financial data. They are separate from the canonical PostgreSQL records.

## Verification

```sh
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m evaluation.check
.venv/bin/python -m evaluation.check --full
```

The local fast suite passed 280 tests and the full suite passed 293 with no skips. The fast suite writes `reports/unit.json`. The full suite writes `reports/phase5.json`. The [CI workflow](../.github/workflows/phase1.yml) targets the full report. Only local execution was verified.

| Coverage | Result |
|---|---|
| [Agent handling](../tests/test_agents.py) | 25 named cases covering budgets, loop termination, partial work, disagreement, malformed outputs, recovery and publication |
| [Evidence trust and authorization](../tests/test_safety.py) | 20 named cases covering untrusted instructions, privacy, permissions, stale access, unauthorized writes and citation integrity |
| Phase 5 catalogue | 8 demo and 37 full-only cases. Each scenario has linked test results and a separate `phase5_check` |
| Earlier gates | 61 ledger, 50 document and entity, 20 policy and 30 contradiction checks |
| [Database integration](../evaluation/phase3_checks.py) | A pinned ledger and artifact feed, verified Neo4j projection and reranked Qdrant evidence pass through the workflow. Later case restriction blocks replay |
| [Offline integration](../evaluation/agent_checks.py) | A complete run over MCP, one local-model run and five simultaneous local-model runs. The suite compares all amounts and summary sentences to the deterministic case |

The local model measurements cover one synthetic example. The report records observed elapsed time, model time, reserved tokens, throughput and process-wide peak memory. The process also loads earlier phases, so the memory figure includes those components. These checks do not establish production performance, general model quality or end-to-end product acceptance.

Phase 6 owns the reviewer API, interface, user actions, evidence lifecycle and integrated reliability checks. The application must bind the authenticated session and trusted order-line inputs at that boundary. The standalone simulator assumes a trusted local caller.
