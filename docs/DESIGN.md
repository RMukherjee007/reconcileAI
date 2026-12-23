# Investigation design and acceptance contracts

[Implementation plan](../README.md) · [Scenario catalogue](SCENARIOS.md) · [Validation protocol](VALIDATION.md)

**Status** · The [architecture decisions](ARCHITECTURE.md) define the target contracts. The [foundation](PHASE1.md), [ledger](PHASE2.md), [evidence pipeline](PHASE3.md), [policy and comparison engine](PHASE4.md) and [bounded workflow](PHASE5.md) have local implementations. All policies and financial records are synthetic. No payment provider is connected.

## 1. Follow one dispute through the system

1. An authorized reviewer chooses the case and historical cutoff. The API checks access and creates a run with a stable request key and committed source watermark.
2. Freeze the visible evidence versions, policy corpus, tool permissions and configuration. Recheck current permissions on each read and before publication. Later restrictions can narrow access.
3. Reconcile payments in code. Extract document claims and map them to parties, order lines, shipments and transactions. Keep uncertain links separate.
4. Retrieve eligible policies and evidence through constrained text search and graph traversal. Both branches use the same snapshot. Compare equivalent claims and collect plausible explanations.
5. Draft findings. Challenge them against contrary evidence. Independently check citations, balances, missing evidence, policy scope and the execution record.
6. Publish a versioned review packet or a status-only packet. A human records the next step. No path moves money, rejects a customer claim or labels an individual as fraudulent.

### Worked acceptance case · MIX-01

For a reproducible fixture, assign synthetic references P1 to the ₹45,000 settled capture, R1 to a linked ₹10,000 settled refund, O1 to the chosen destination, S1 to a carrier scan at a different location, I1 to the invoice and L1 to an authorized reuse signal. A merchant statement M1 says delivered. Policy V1 requires a verified destination for a conclusive finding. No approved redirect is visible.

| Report section | Required result |
|---|---|
| Ledger | ₹35,000 unrefunded from P1 and R1. This arithmetic alone establishes no entitlement. |
| Evidence | Show M1 alongside O1 and S1. A delivery scan alone cannot establish receipt by the intended person. |
| Relations | Show the I1–L1 reuse signal without the other party’s identity. |
| Findings | Two signals for review. Do not count the original customer allegation as a third confirmed contradiction. |
| Disposition | Completed investigation, abstain on merits, request destination authorization and issuer confirmation. Cite V1. |
| Follow-up | A verified redirect resolves the geography issue in a new run. The invoice question stays open until separately resolved. |

## 2. Components and ownership of data

| Component | Owns | Contract |
|---|---|---|
| FastAPI service | Case access, ingestion, investigation commands, review actions | Validate schemas, authorize per object, enforce request keys and expected revision. |
| PostgreSQL | Canonical operational events, claims, links, policy versions, snapshots, jobs, reviews and audit | Commit a change and its projection job together. Index by scope, case, event key, source version and recording sequence. |
| Protected artifact store | Original documents, normalized text, permitted previews | Immutable version per change with checksum. Never expose storage paths to agents. |
| Projection workers | Neo4j graph and Qdrant search index | Materialize only permitted evidence and version tags. Store applied watermarks, retry safely and rebuild from approved records. |
| Investigation workflow | Bounded LangGraph orchestration, typed read-only tool calls and verification | One run per frozen snapshot and configuration. No general database credentials for agents. |
| Review application | Investigator worklist, five case and research views, decisions and history | Only the API can persist an authorized review. All displays respect removals and current scope. |
| Offline evaluation | Simulator, hidden truth, labels, metrics and model registry | Separate credentials and storage. Investigation roles cannot query labels or future outcomes. |

### Core records to specify before migrations

All operational records use stable opaque IDs, tenant scope, a source revision and recorded time. Each amount includes integer minor units and currency. Source timestamps retain original offset, precision and trust level.

| Record group | Required fields and constraints |
|---|---|
| Case and dispute line | Case ID, claimant role, category, filing time, parent case, disputed order lines, requested amount, state, revision. Multiple cases may reference a line. |
| Payment event | Processor, account, external event ID, payload digest, payment leg, event type, parent reference, amount, occurrence and recording metadata. Unique within processor/account/event scope. |
| Allocation | Posting, order line, payment leg, quantity, amount, conversion reference, allocation status. Sum of allocated parts must match the allocated posting. |
| Evidence and claim | Artifact version, uploader role, issuer, page or text offsets, extraction method, language, subject, predicate, value, units, polarity, time interval, confidence and review state. |
| Relationship | Typed endpoints, validity interval, recording interval, source claim IDs, verified or candidate status, method, reason and superseding link. |
| Policy clause | Policy ID, version, trusted issuer, region, category, product, merchant scope, trigger, valid interval, recording time, priority, exceptions and clause span. |
| Run and step | Snapshot ID, case revision, actor scope, mode, input manifest, model and prompt versions, limits, attempt number, state, tool names, timing and sanitized error codes. |
| Finding and report | Typed finding, compared values, supporting and contrary citations, explanation status, unresolved needs, rule version, verifier result, disposition and superseded report ID. |
| Review and audit | Review ID, report revision, action, actor, time, reason, evidence requests, optional second reviewer and access history. Store minimal authorized metadata. |
| Job and projection | Stable job ID, source revision, target index, watermark, retry count, lease, deletion marker and last error. One committed effect per job and target. |

## 3. Reconciliation and time rules

**Lifecycle.** Track separate event chains for authorization, capture, refund, refund reversal, chargeback, fee and settlement. A payment may have multiple captures and refunds. An authorization may expire, be voided or remain partly unused. A pending refund may settle or fail. Only a linked settled refund can have a settled refund reversal. Corrections append a new revision. Hold invalid or unmatched events for reconciliation and never manufacture a missing transition.

**Amounts.** For each matched leg and currency, subtract valid settled capture reversals from settled captures to obtain net captured principal. Subtract linked settled refund reversals from settled refunds to obtain net refunds. Subtract net refunds from net captured principal for the unrefunded principal. Report pending refunds, chargebacks, final credits, fees and conversion adjustments in separate columns. Reconcile overlapping final credits by posting identity and allocation before asserting exposure. Never treat the arithmetic as a refund recommendation. Negative or ambiguous balances produce a diagnostic and block a definitive total. Keep exact source amounts, conversion rates, effective dates, rounding rules and deterministic allocation remainders.

**Idempotency.** Same scoped event ID and payload means another receipt of one event. Different payload under that ID becomes a collision requiring review. Equal amounts at equal times with distinct event IDs remain distinct. Apply the same request-key principle to workflows and reviewer submissions. A changed request under the same key returns a conflict.

**Two clocks.** For cutoff T and committed watermark W, a version is knowable only if recorded by T and committed by W. Resolve the latest known version before checking its domain validity. Apply termination and correction records only if known then. Modern access restrictions always override historical visibility. Represent scheduled events separately from confirmed occurrences. Unknown recording time excludes historical use. Missing occurrence time permits an explicitly undated claim, never inferred chronological order. Resolve known offsets in UTC, retain originals and display uncertainty for overlapping precision intervals.

**Consistency.** Enforce visibility before search, traversal, features, summaries, caches and counts. For the demo use an exact search over permitted snapshot candidates and a filtered graph. Later indexes must support equivalent visibility or fall back to the exact restricted set. Recheck retrieved IDs against PostgreSQL. A current index watermark alone does not guarantee valid historical results. Replay records the permitted evidence manifest, versions and retrieval results. Recomputed model wording may differ. Label missing versions, restrictions and fresh model runs explicitly.

## 4. Ingestion, matching and retrieval

**Ingestion.** Validate size, MIME type and readability. Keep attachments inert. Extract selectable text first, then use OCR on eligible pages. Record per-page outcome, offsets, raw and normalized value, uncertainty and original-language span. Distinguish absent, empty, unsupported, restricted, unreadable, withdrawn and processing failed. Recoverable evidence gaps create specific requests. A failed required processing step also affects execution status.

**Matching.** Prefer strong scoped identifiers. An invoice key combines trusted issuer, invoice number and relevant series or period. Tracking keys include carrier and shipment interval. Preserve multiple candidates, direction and role. Names, shared addresses, devices, instruments and phone numbers alone cannot merge identities. A possible link never becomes a verified fact through repetition. Require reviewed or independently corroborated matches and record their evidence. Allow corrections to expire links and invalidate dependent reports.

**Graph.** Model customer, account, merchant, storefront, order, line, payment, refund, chargeback, shipment, delivery, dispute, artifact, claim and policy version. Preserve the screenshot’s customer–order–payment–merchant, order–delivery, payment–refund and dispute–invoice paths. Include order replacements, returns, multiple payment legs and supporting or conflicting claims. Every edge carries provenance and time. Follow the [task-specific depth limits](ARCHITECTURE.md) with a visited set and per-query budgets. Expand only allowed relation types. Mark truncation. Return cross-case overlap through an explicitly authorized aggregate tool, never unrestricted traversal.

**Policy.** Restrict to the trusted synthetic corpus known at T. Select each clause by its own trigger, such as purchase, filing or review date. Use start-inclusive, end-exclusive validity, explicit timezone and deadline inclusivity. Apply jurisdiction, category, product and contract scope before ranking. Resolve declared precedence, exceptions and referenced exclusions. Unclear triggers, equally ranked conflicts, missing exceptions or unsupported scope block dependent conclusions. A merchant attachment cannot amend the policy library.

**Retrieval.** Use scoped keyword search plus Sentence Transformers vectors, fuse ranked lists by reciprocal rank and add verified graph paths, time dependencies and relevant counterevidence. Record mode, top K, scores, versions, truncation, missing sources and reranking. Group duplicate spans by original source. Search for evidence that could disprove the leading interpretation. Never interpret empty or truncated retrieval as proof of absence.

## 5. Findings, agents and report gates

Compare claims only after lining up identity, role, order line, payment leg, time interval, state, quantity, currency, unit and source independence. Classify temporal, monetary, identity, geographic, semantic, cross-document, cross-case, policy, transaction-state and provenance discrepancies. Check corrections, gift instructions, currency conversion, fees, duplicate notifications and related orders before assigning severity.

| Finding state | Minimum basis |
|---|---|
| Confirmed contradiction | Mutually exclusive claims for the same verified scope and time, reliable extraction, explicit incompatibility rule and evidence for both sides. Establishes a conflict between claims only. |
| Potential contradiction | Apparent mismatch with unresolved identity, timing, authority or context. |
| Explained discrepancy | Cited explanation reconciles the mismatch. |
| Insufficient evidence | An essential comparison fact or proof is absent. |
| Data quality issue | Parse, precision, duplication, source integrity or synchronization problem prevents a reliable comparison. |

### Workflow and tool boundaries

| Role | Inputs and allowed work | Output to validate |
|---|---|---|
| Orchestrator | Case scope, frozen manifest and permitted task graph | Bounded task plan, required branches and budgets |
| Evidence | Read selected artifact spans, linked claims and extraction state | Attributed facts, allegations and missing documents |
| Transaction | Read deterministic reconciliation and timestamp results | Referenced balances and anomalies with no model arithmetic |
| Graph | Query approved paths and allowed overlap signals | Relationships, matching basis, uncertainty and limits |
| Policy | Find applicable versions and read clause spans | Applicability explanation, exceptions and gaps |
| Detector | Compare typed claims with explicit rules, request semantic review where needed | Classified findings and their supporting and contrary sources |
| Critic | Check candidate findings against original authorized sources and counterevidence | Challenges, unsupported assertions and requests for revision |
| Report | Assemble validated findings using a restricted schema | Draft packet for independent verification |

Start with local typed functions and expose the same allowlisted reads through MCP in the full build. The service binds actor, case and snapshot. Tools accept scoped identifiers and bounded query options. Untrusted evidence never supplies tool privileges, prompts or policy. Exclude free-form SQL, Cypher, URLs, filesystem access and writes. Use stable result IDs, isolated branch outputs and deterministic merging. Record tool names, timings, source IDs and findings without private reasoning, secrets or raw sensitive content.

**Proposed initial budgets per run** · 20 workflow transitions, 12 external tool calls, 60 seconds of model time, 16,000 total model tokens, one schema repair and one critic revision. At most two retries for transient reads with backoff inside the original budgets. Enforce a configured spend ceiling before paid calls, with external spending disabled by default. Stop unchanged repeated calls. Version and tune limits on development runs.

**Verification.** Require accessible cited source version and exact span or ledger ID for every material assertion. Validate amount, units, time, identity, provenance, scope and clause match. Check that quoted evidence actually supports the statement and preserve contrary evidence. For machine-verifiable claims recompute independently. For ambiguous semantics, surface the quote as an attributed claim for human verification. A critic’s agreement is insufficient. Unverified assertions are withheld. If required support fails, publish only a safe status and missing requirements.

### Separate three state dimensions

| Dimension | Values and behavior |
|---|---|
| Execution | Queued, running, completed, partially completed, failed or cancelled. A required branch failure cannot yield completed. Optional degradation is visible. |
| Disposition | Ready for human review, request evidence, escalate or withhold. Include all reasons such as insufficient evidence, conflicting evidence, policy unresolved, budget exhausted and restricted access. |
| Review | Pending, accepted, rejected, overridden, awaiting evidence, second review, closed or reopened. A new report revision can supersede an old one. |

Apply in order. Denied access stops disclosure. Failed, cancelled or incomplete required work withholds substantive conclusions. Material conflict or unresolved policy escalates. Missing required proof requests specific evidence. Otherwise present a cited recommendation to a reviewer. Record every applicable reason even when a higher priority condition wins. A completed run may correctly abstain. A confidence score cannot override any gate. Omit numeric confidence until calibrated on separate data.

## 6. Service and review contracts

[Phase 6 implementation and local operating limits](PHASE6.md)

| API operation | Response and guard |
|---|---|
| Register evidence or ingest events | Accepted IDs, duplicate status or per-item validation failures. Ingestion role only. |
| Start case investigation | Authorized case, cutoff, mode, revision and request key yield a run ID and frozen manifest reference. |
| Read run, timeline, graph and citations | Paginated scoped results with versions, truncation and explicit unavailable states. |
| Record review, second review, evidence request or reopening | Require expected revision, actor authority and reason. Reject stale writes and link the next revision. |
| Restrict or remove evidence | Privileged operation invalidates serving access immediately, queues derived deletion and verifies completion. |
| Read benchmark comparison | Research role sees aggregate metrics and approved synthetic examples only. |

**Five views.** Overview shows case amount breakdown, missing evidence, flags, status and review controls. Graph distinguishes verified and possible links and shows permitted provenance. Timeline offers occurrence and recorded-time views with a cutoff selector. Trace shows structured step results, retries, degradation, budgets and verification. Benchmark view compares quality, coverage, latency and cost with denominators. Provide keyboard-operable alternatives to graph navigation, text labels for severity and empty, loading, stale, unavailable and denied states.

**Recovery.** Commit event and outbox atomically. Checkpoint after validated steps and resume only with compatible versions and renewed authorization. Scope caches by access revision, snapshot and model configuration. On projection lag, use a verified equivalent fallback or withhold affected work. For withdrawal or removal, deny reads first, then invalidate reports, caches, graph edges, indexed spans, previews and stored traces. Apply tombstones before restoring service from a backup. Retain only permitted audit metadata and report unreplayable evidence honestly. Recheck the case revision before accepting a review.
