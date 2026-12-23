# ReconcileAI review of Phases 1–7

**Decision** — Keep the project in the synthetic, human-reviewed demo setting. Fix recovery and ledger correctness first. The automated suite is healthy, but several documented safeguards fail when the inputs or the order of operations change. The application does not execute payments.

## Scope and verification

Reviewed the [implementation plan](../docs/IMPLEMENTATION_PLAN.md#2-implementation-work-packages), [architecture](../docs/ARCHITECTURE.md), phase notes, [catalogue](../docs/SCENARIOS.md), [validation protocol](../docs/VALIDATION.md), migrations, simulator, Python services, review UI, offline research, tests and CI. I treated the earlier decision to use synthetic results and reserve the human sample as intentional.

| Check | Result |
| --- | --- |
| Fresh full evaluation in an isolated workspace | 400 Python tests passed. Includes database, projection, local inference and offline study checks. |
| Catalogue | All 280 functional and 20 research checks passed, including 57 demo scenarios. The count measures linked tests passing. It cannot establish that every invariant holds. |
| Frontend | Build and Chrome checks passed at 1440 and 390 pixels for MIX-01, 03, 04, 20 and 45, plus the offline form. Other UI observations below come from response data and code inspection. |
| Static checks | Ruff lint, format and offline lock check passed. |
| Independent probes | Two runs produced identical JSON. Controlled faults below are explicitly marked. No live case data was used. |
| Research release | The fresh study retained R and withheld release. The supplied review sheet has 100 rows with zero priorities filled. |

[Run summary](baseline.json) · [Diagnostic source](probes.py) · [Observed values](observations.json)

Run `.venv/bin/python -m audit.probes` from the project root with the project dependencies installed. These are observations, so a successful process exit only means the probes ran. Compare individual outputs with the acceptance criteria below. The probes use disposable stores. The restart probe intentionally makes its own temporary database unreadable by the current Store constructor. The full suite writes generated results, so it was run in a separate copy.

This review sampled combinations beyond the catalogue. It does not certify every permutation or independently re-label all 300 scenarios. Docker was unavailable, so container startup and restoration from a deployed volume remain unverified. No application behavior, existing tests, study outputs or human annotations were changed.

## Findings that block broader use

### 1. Resubmitting withdrawn evidence can prevent startup · Phases 3 and 6

**Reproduced through the API and a fresh on-disk store** — `lifecycle`. On RA-4145 submit upload-1, withdraw it, then submit new content under the same reference. Responses are 200, 200 and 500. Two entries both have version 2. Both projection tasks remain pending. Opening a fresh Store on the same database raises `immutable artifact version conflict`.

[Ingest](../backend/reviews.py#L194) removes old content for privacy, then derives the next version from the number of surviving rows. Case changes and the successful request receipt commit before projection. [Visibility](../backend/documents.py#L111) rejects conflicting versions and [startup recovery](../backend/reviews.py#L270) drains every case without isolating this failure. REV-15 stops after withdrawal.

**Acceptance** — Persist a monotonic high-water mark per case and reference across erasure. Validate before committing. Repair existing collisions without restoring withdrawn text. Repeat submit → withdraw → submit twice, retry each key, interrupt after commit, then restart. Only the newest authorized content should be visible. Quarantine an invalid case and allow unrelated cases to open.

### 2. Settlement chronology is reversed around a void · Phase 2

**Reproduced with ledger events** — `ledger.settlement_after_void` and `ledger.void_after_settlement`. A capture notice for 1,000 minor units on day 1, void on day 2 and settlement of 300 on day 3 books 300 without an issue. Moving the settlement to day 2 and the void to day 3 withholds the valid 300 as `settlement_before_capture`.

[Capture handling](../backend/ledger.py#L147) compares settlement time with the last notice state. The void check only fires once the accumulated amount reaches the original total. The [lifecycle contract](../docs/ARCHITECTURE.md#L31) preserves settled portions.

**Acceptance** — Resolve the notice state at each settlement time. Preserve earlier settled amounts, close the remaining balance at void, withhold later or ambiguous portions, and test equal timestamps, out-of-order arrival, multiple partials and late corrections.

### 3. Cumulative chargeback credits exceed principal and disappear from the report · Phases 2 and 5

**Reproduced with ledger events and the workflow** — `ledger.two_final_credits` and `credit_projection`. Two unique ₹40,000 credits against one ₹45,000 capture produce ₹80,000 of final credits with no issues. The workflow returns `ready_for_human_review` with ₹45,000 unrefunded and omits the final credits. A separate ₹80,000 pending refund generates no warning either.

[Chargeback checks](../backend/ledger.py#L345) compare each credit to the original total and check for refund overlap. [Transaction output](../backend/agent_tools.py#L85) excludes final credit, lost exposure, reversals and fees. FIN-28 repeats one economic key and does not cover two distinct credits.

**Acceptance** — Reconcile unique postings cumulatively by capture, line, currency and leg. Flag excess or ambiguous exposure and block clean readiness. Display settled refunds, pending amounts, chargebacks and reversals separately. Keep the existing definition of unrefunded principal. Never subtract a chargeback a second time. Include split baskets and reversals in both orders.

### 4. Posting authority and coverage scope depend on caller discipline · Phases 1 and 2

**Reproduced at the ledger boundary** — `ledger.source_authority` accepts a merchant capture, customer refund and customer completeness marker and reports ₹35,000 unrefunded with no issues. `ledger.different_coverage_account` accepts a marker from the default account for a capture in a different account. This test supplies typed facts directly. It does not show that an evidence upload can create a posting.

The [reference authority map](../backend/domain.py#L21) has no equivalent enforcement in [Fact validation](../backend/events.py#L136). [Coverage](../backend/ledger.py#L446) checks a case-level timestamp and state. The [design](../docs/ARCHITECTURE.md#L40) requires source and scope completeness.

**Acceptance** — Authenticate each producer and constrain permitted event types at ingestion. Require coverage of each contributing source, account and interval or a verified manifest covering them. Test an omitted feed, a mid-period gap and an explicitly authorized consolidated feed.

### 5. Missing or negative delivery proof can pass review · Phases 4–6

**Reproduced through the API** — `policy`. RA-4122 resolves receipt@2 with a signed-receipt requirement. The cited fields are invoice and order. Its timeline has capture and coverage only. The run has no gaps and accept returns 200. The fixture supplies a July 1 purchase trigger alongside a January 1 capture, with no supporting purchase event in the timeline. MIX-22 checks clause selection only.

**Controlled statement substitutions** — `delivery.negative` and `delivery.incomplete`. Replacing the control delivery value with `not_delivered`, or setting completeness to false, still yields readiness. [The detector](../backend/contradictions.py#L494) checks certainty and verification. [Policy](../backend/policy.py#L244) emits requirements but [the tool](../backend/agent_tools.py#L143) and [disposition logic](../backend/report_gate.py#L56) do not bind each effect to matching proof. [Fixture numbers](../simulator/review.py#L213) determine which scopes require delivery.

**Acceptance** — Derive required proofs from the selected clause, item and trigger evidence. Require affirmative, complete, authorized evidence for the right recipient and destination. Report negative, absent and contradictory states distinctly. Test the actual review endpoint with missing, expired, wrong-line, unsigned and valid signed receipts. Acceptance here records a review decision only.

### 6. Verification can certify a wrong ledger projection · Phase 5

**Controlled internal fault** — `snapshot`. Incrementing captured and unrefunded by 100 minor units before the workflow starts leaves the original posting unchanged. The completed report displays 4,500,100 instead of 4,500,000 and is ready for review. This simulates a projection bug.

[The loader](../backend/casework.py#L114) checks access and version then returns the same snapshot. [The verifier](../backend/report_gate.py#L101) checks branch equality, citation identities and an arithmetic identity. A consistent error shared by both reads survives.

**Acceptance** — Independently reconcile displayed amounts against authorized immutable postings and allocations at the pinned cutoff. Reject wrong amount, currency, leg, duplicate citation, omitted reversal and stale source versions even when branch output and totals agree.

### 7. Review projections lose findings and can show future evidence · Phases 3–6

**Reproduced in API data** — `ui`. RA-4111 reports both conflicting provenance and possible reuse. Only reuse reaches the [findings panel](../frontend/src/panels.tsx#L458). RA-4105 lists the same ledger refund R twice, once as settled and once as verified. This duplicates the display, without doubling the ledger. RA-4141 reports a truncated path while the displayed graph has only a case-to-capture edge.

**Controlled cutoff test** — `delivery.future`. A January 5 delivery recorded January 12 appears as verified in the January 8 timeline. The detector correctly requests delivery confirmation. [Case assembly](../backend/casework.py#L153) appends supplemental rows directly, builds graph edges from timeline rows and [recomputes findings](../backend/casework.py#L223) from a subset of detector inputs.

**Acceptance** — Build every view from the same authorized, cutoff-filtered records. Render the verified findings by stable ID and revision, label preliminary observations separately, preserve typed graph edges and deduplicate by scoped posting identity. Assert parity across the API, exported sample and browser with late and withdrawn evidence.

### 8. Second review can be lost or stranded · Phase 6

**Reproduced through ordinary store and API operations** — `routing`. Assign Noah, then revoke his access. He remains assigned. Maya cannot reopen and Noah cannot accept. Both calls return 403. There is no explicit reassignment route. In `repeated_advance`, a second stage advance leaves cutoff, documents, timeline, policy, graph and observations unchanged, clears Noah's assignment, and allows Maya to accept after another run.

[Ingestion](../backend/reviews.py#L208) clears the assignment unconditionally. [Restriction](../backend/api.py#L223) does not reroute work. The [review guard](../backend/reviews.py#L510) depends on the current assignee.

**Acceptance** — Persist the requirement for independent review separately from the assignee. Make no-change advances idempotent. On revocation, hold the case for authorized reassignment with a reason and audit history. Test revocation before and after a concurrent decision and genuine late evidence.

## Additional findings

### 9. Evidence time and stream limits are synthetic constants · Phases 1, 3 and 6

**Reproduced** — `lifecycle` dates newly submitted proof January 2 in a case already at January 8. [Materialization](../simulator/review.py#L114) uses a default day and [maps uploads](../simulator/review.py#L336) to a reviewer source. [Case construction](../backend/casework.py#L44) fixes both watermarks at 1,000. In `document_limit`, a constructed input of 1,000 distinct uploads plus two base papers leaves only 1,000 visible records. The final upload is absent. This exercised materialization and filtering directly.

**Acceptance** — Store trusted receipt time, separate claimed event time, producer and monotonic stream sequence. Pin actual watermarks for each investigation. Make the simulator clock explicit. Test 999, 1,000 and 1,001 records, withdrawals, replay at earlier cutoffs and a newly accepted proof after the last cutoff. Surface an explicit limit if further inputs cannot be processed.

### 10. Replay equivalence ignores a changed investigation · Phases 5 and 6

**Controlled retrieval outage** — `replay`. At a fixed case version and profile, change the simulator's vector fault between runs. Retrieval changes from rules to keyword and the manifest snapshot changes. The response still reports equivalent. [Run creation](../backend/reviews.py#L369) decides this before execution. [Runtime source tracking](../backend/runtime.py#L20) covers backend Python files while the simulator also determines the active inputs.

**Acceptance** — Compare completed input and execution manifests, including scope, effective retrieval, source versions, dependencies and fallback. Explain differences. Distinguish an intentional comparison with a new snapshot from reproducible replay. Preserve denial for withdrawn data. Test an unchanged replay as a positive control.

### 11. Research citation scores reuse the verifier's decision · Phase 7

**Code inspection and deliberately invalid scorer input** — `invalid_reference_metrics`. With one wrong assertion, a nonexistent citation, version −1 and a faulty verifier indicating success, the scorer reports accuracy 0, citation precision and recall 1, and post-check unsupported rate 0.

[Trial construction](../evaluation/research/arms.py#L313) retains a final answer exactly when it has accepted citations. It marks a proposal invalid only when citations are absent. [Scoring](../evaluation/research/arms.py#L375) reuses those fields. Consequently, on generated rows with nonempty denominators, the three citation and support metrics are forced to 1, 1 and 0. This does not invalidate separately computed accuracy or coverage. It prevents those three metrics from establishing independent support under the [evaluation protocol](../docs/VALIDATION.md#L100).

**Acceptance** — Score persisted outputs against a separately constructed source registry and assertion-level expected support. Check permission, case, version, span and meaning. Mutate each field independently and require the appropriate metric to worsen. Keep historical results labelled as internal consistency checks until rerun.

### 12. Some evaluation controls are narrower than their labels · Phases 6 and 7

**Inspection** — [Relevance](../evaluation/research/arms.py#L167) counts M, S, V and L as counterevidence by reference type. A merchant statement can corroborate or contradict the same complaint. [Template separation](../evaluation/research/text.py#L115) checks two literal template names. [Queue counterfactuals](../evaluation/research/queue.py#L238) inject metadata after feature construction. These are useful structural checks with limited evidence about semantic relevance, template leakage or end-to-end fairness.

**Acceptance** — Grade evidence relative to a specific assertion and polarity. Audit renderer provenance and overlap from the actual split contents. Vary attributes upstream before rendering and feature extraction and compare paired predictions and dispositions. Keep the [100-packet blind sample](../review/phase7/README.md) independent. Rescore after human review and record unresolved disagreements.

## Architecture and test coverage

**Strengths worth retaining** — Integer monetary amounts, explicit abstention, versioned case updates, read-only investigation tools, source span checks and a separate offline research workflow limit the consequences of failures. The cross-issuer invoice control in `different_issuers` produced no false conflict. The standard browser flow, stale-write handling and existing recovery tests all ran successfully.

**Boundaries to address before expanding beyond the local demo**

- **Case scope.** The [server](../backend/server.py#L24) explicitly enables demo sessions. The [review store](../backend/reviews.py#L107) uses a case JSON record with exclusions for denied reviewers. This is separate from the [foundation case grants](../migrations/001_foundation.sql#L14) and ledger and evidence adapters. Connecting PostgreSQL alone does not consolidate those paths. Use one positive case authorization decision across listing, reading, evidence, projection, report and replay. Test two reviewers with disjoint grants and a mid-run revocation.
- **Durability.** [Store initialization](../backend/reviews.py#L40) keeps checkpoints in a local SQLite journal even when case records are in PostgreSQL. [Drain](../backend/reviews.py#L227) does projection work while holding the case transaction and process lock. Single-worker operation is documented. Before scaling, use durable task ownership, bounded retries, isolated failure handling and version checks before publishing. Exercise independent process restarts, a lost checkpoint volume, a permanently invalid task and deletion during recovery.
- **One authoritative case view.** The review store rematerializes fixture evidence and separately computes workflow, timeline, graph and UI findings. Settle the source, cutoff, coverage and authorization contract once. Reuse that selection everywhere while keeping monetary verification independent. This directly addresses findings 4–7 and 9–10.

**Examples of catalogue gaps**

| Existing check | Extra regression to add |
| --- | --- |
| [FIN-28](../tests/test_finance.py#L231) | Use distinct economic keys, partial line allocations and a cumulative excess. |
| [REV-15](../tests/test_delivery.py#L318) | Resubmit the same reference after erasure, then reopen the database. |
| [MIX-22](../tests/test_delivery.py#L472) | After choosing the correct clause, verify compliance and attempt a review with missing proof. |
| [MIX-33](../tests/test_delivery.py#L545) | Use two separately persisted cases sharing one net credit, race both reviews and assert no double attribution. The fixture has two dispute events in one case. |
| [OPS-06](../tests/test_delivery.py#L139) | Interrupt the extraction boundary, confirm no extracted claims escape, then retry. The current path sets a simulated failure flag. |
| [ML-16](../tests/test_research.py#L168) | Verify the measured gap against independently authored samples and artifact-only controls. The named unit check compares two toy score arrays. |

## Recommended work order

1. Repair and isolate failed evidence recovery, including existing damaged records. Add the API and restart tests before changing persistence.
2. Correct posting lifecycles, aggregate exposure, source authority, coverage and independent monetary verification. Run the same cases through ledger, workflow and reviewer output.
3. Bind policy obligations to evidence. Unify temporal filtering and reviewer projections. Preserve independent review through reassignment and unchanged submissions.
4. Pin replay inputs and replace fixed watermarks. Validate case grants and crash recovery before expanding deployment.
5. Separate research scoring from verification and rerun the affected comparisons. Keep experimental models offline while independent review remains pending.

Promote each diagnostic into an assertion of the desired behavior in its owning test suite. Keep the original 300 scenario IDs stable and track these combinations separately.
