# Architecture decisions · Phase 1

[Implementation plan](../README.md) · [Detailed contracts](DESIGN.md) · [Experiment protocol](VALIDATION.md)

These are design commitments for synthetic disputes. The [implementation status](../README.md) describes the subset that runs today. Keep the 300 catalogue IDs stable and add variants under those IDs for the refinements below.

## 1. One modular application

Keep a single Python backend. Separate domain functions, application orchestration and adapters through explicit typed inputs and outputs. Run offline evaluation outside the investigator's data boundary. Extract a service only if actual throughput, deployment or isolation measurements require it.

| Boundary | Allowed dependencies and responsibilities |
|---|---|
| backend/domain | Python standard library. Payment, refund, dispute, policy and reconciliation rules. Accept immutable values, return deterministic results. No storage, frameworks, environment, clock or model access. |
| backend/temporal and evidence | Select eligible versions, normalize permitted observations and preserve authority and provenance. Use domain types. |
| backend/investigations | Orchestrate domain rules, verification, sufficiency and views. Depend on ports owned by the application. |
| backend/ingestion, entity_resolution, knowledge_graph, retrieval and contradictions | Implement bounded claim extraction, matching, projection and comparison. Reference stable source IDs. Never bypass the scoped snapshot. |
| backend/agents, verification and confidence | Assemble a draft, independently check it and withhold unsupported claims. Scores cannot override rule outcomes. |
| backend/api, security, infrastructure and observability | Authenticate, bind access grants, implement adapters and transactions, register providers, enforce budgets and collect sanitized telemetry. |
| simulator, evaluation and research | Create worlds, emit authorized observations and score predictions. The application cannot import these packages. Keep hidden outcomes, model training, graph ML, NLP and ablations offline. |
| frontend, tests, data, configs and deployment | Add React views, unit, integration, property, adversarial and end-to-end tests, versioned settings and isolated local deployment when needed. |

Create modules as behavior arrives. PostgreSQL remains canonical. Neo4j and Qdrant remain replaceable projections. Keep financial calculations in Python. Defer Kubernetes, Kafka, microservices, autonomous planning agents, blockchain, reinforcement learning, training a foundation model, live payment integration and autonomous financial actions. Temporal graph networks remain optional research.

## 2. Financial rules before migrations · WP1 → WP2

The simulation models separate chains per economic object. A receipt is an observation of a state or transition. Only a distinct authorized posting changes a balance. A settlement report repeats the posting identity when confirming a capture. Normalize the feed to a single booked event per posting before arithmetic. Two different event IDs do not establish two postings.

| Object | Valid progression | Effects and prohibited transitions |
|---|---|---|
| Authorization | Created → authorized or failed. Authorized → partially used, consumed, expired or voided. Partially used → partially used, consumed, expired or voided for remainder. | Reserve only. No capture beyond remaining authorization without explicit adjustment. Failed, voided and expired cannot fund new captures. |
| Capture | Created → captured or failed. Captured → settled in one or more linked portions, or void for still-unsettled remainder. | Each settlement portion books once. An unsettled void never reverses settled principal. Reject excess allocations. |
| Capture reversal | Pending → settled or failed, linked to settled capture | Reverse only available principal. If refunds already consume it, surface overlap and withhold the conflicting balance. |
| Refund | Requested → pending → settled or failed. Requested may be cancelled before processing. | Only settlement reduces unrefunded principal. A retry after failure has its own ID. A completed refund never transitions directly to failed. |
| Refund reversal | Pending → settled or failed, linked to settled refund | Restore only linked principal, up to unreversed refund amount. Several partial reversals can sum to a full one. |
| Chargeback | Open → under review → won, lost or withdrawn. A permitted reopening creates a new linked review cycle. | Track open exposure and final credits separately. Require an allocation before combining with refund exposure. |
| Dispute | Open → investigating → awaiting evidence or human review → closed. Awaiting evidence can resume investigation. | New evidence or authorized reopening creates a linked revision. No financial postings originate from a review. |

Unlisted transitions fail closed. Source adapters may attest an opening settled balance with provenance when prior states are outside the simulated window. Label opening records explicitly. Never infer missing intermediate events. Distinguish an out-of-order parent waiting for linkage from an invalid chain. Corrections supersede observations by recording time, while economic reversals are new postings. Reconcile parents before children, never by arrival order. Keep uncertain causal ties unresolved.

Use integer minor units by currency and leg. Conserve allocations, including explicit rounding residuals. Sum posted capture portions less settled capture reversals, then subtract settled refunds net of their settled reversals. Exclude pending, failed, open and unmatched amounts. If the feed is incomplete, label known postings as partial and withhold definitive totals. Record source coverage intervals so absence of a refund can be established only for a complete source and scope. Test FIN-04/05 with different notification IDs for the same posting versus two genuine postings, and FIN-20 with a missing ledger interval.

## 3. Authority and evidence requirements · WP1 → WP5

| Fact | Preferred source | If unavailable or contested |
|---|---|---|
| Authorization | Processor authorization record | Preserve assertions and seek processor evidence. |
| Settlement and refund completion | Linked booked settlement and refund postings | Merchant text and screenshots remain claims. Reconcile disagreeing ledgers before computing totals. |
| Dispatch | Carrier acceptance for matched shipment | A generated shipping label proves no handoff. |
| Destination and delivery | Order destination plus authorized redirect, carrier location, signed receipt or verified recipient | A location scan establishes a recorded location. It cannot establish recipient identity alone. |
| Invoice identity | Issuer, series, number and corroborated ownership | Request issuer confirmation. A reuse signal is a lead. |
| Policy | Versioned trusted corpus with scope, effective interval, recording time and applicable trigger | Withhold dependent conclusions when unavailable. |
| Customer intent | Attributed customer communication | Do not infer intent from account associations. |

First align item, leg, period and party. Group copies by independent origin. Check extraction quality. Preserve conflicting authoritative sources, request resolution and escalate. A high-confidence prediction cannot promote a source. Add paired controls to DOC-16, CON-02 and REV-06.

| Synthetic item-not-received case | Requirement | Failure action |
|---|---|---|
| Original transaction and payment state | Mandatory for amount | Request settlement records and suppress unsupported totals. |
| Refund history and coverage | Mandatory for reconciliation | Request complete linked history. Do not default unknown to zero. |
| Complaint and order lines | Mandatory | Request attributed complaint or order details. |
| Applicable clause | Mandatory for policy-based finding | Escalate missing, ambiguous or conflicting policy. |
| Delivery proof | Conditional on a delivery conclusion under simulated V1 | Require destination and verified recipient evidence. Request missing proof. Check approved redirects before flagging. |
| Merchant response | Required if clause or material conflict calls for clarification | Ask the relevant party for the disputed detail. |
| Historical disputes | Optional context under explicit permission | Avoid uniqueness or guilt claims. |

V1 is a fictional physical-goods policy for IN/INR item-not-received cases, triggered by purchase on or after 2026-01-01 UTC. The reference world uses one order, one payment leg, one parcel and preverified structured observations. Unsupported inputs must be withheld. Additional categories require their own matrices.

Apply execution and permission gates first, then assess material conflicts and policy, missing proof, independence and uncertainty. Collect all reasons and evidence requests. Only complete, grounded findings can reach review. Calibrate confidence separately. For MIX-01 escalate material discrepancies while requesting both proofs. For MIX-03 request delivery proof before Jan 10 and recipient proof after the scan. For MIX-45 supply a cited packet for review.

## 4. Graph queries · WP3 and WP4

Replace the universal two-hop limit with typed templates. Begin at the smallest useful depth. Expand only with authorization, matching scope and a declared need.

| Query | Initial depth | Allowed route |
|---|---:|---|
| Original payment | 1–2 | Dispute to transaction directly or via order |
| Refund reconstruction | 2–3 | Transaction to refund and reversal |
| Invoice reuse | 2–3 | Dispute to invoice to authorized overlap signal |
| Shipment | 2–4 | Order through line, shipment and delivery |
| Replacement | 3–5 | Order through verified replacement lineage to shipment |
| Cross-case investigation | Up to 5 | Restricted aggregate service only, approved paths and permitted output fields |

Apply scope and cutoff before expanding each edge, including counts. Start at 50 eligible neighbors per node, 250 unique nodes per query and a one-second traversal budget, whichever binds first. Stable ordering, visited IDs, deduplication and explicit truncation are mandatory. Never infer absence from truncation. Test two-hop misses against deeper approved paths, hub cases, cycles and forbidden neighbors with ENT-16, ENT-17 and MIX-41. Record depth, latency and recall per template.

## 5. Reproducibility and provider boundaries · all packages

Record per run the input IDs and content versions, tenant, case, cutoff, committed watermark, policy trigger and version, configuration digest, dataset and schema version, DB and graph schemas, extractor, embedding, reranker, generator, classifier, graph model, retrieval settings, prompts, contradiction rules, reconciliation version, workflow, evaluation configuration and source commit. Record unavailable and unused components explicitly. In a working tree without a commit use a source digest. Keep evaluator-only fields such as seed, scenario ID, answer key and split out of runtime tools. Link evaluation records to the permitted run manifest offline. Replays with changed providers, artifacts or permissions must disclose non-equivalence.

Define interfaces at first use. Each adapter declares provider, model version, configuration, resource budget and a typed failure response. Supply scripted test doubles and local implementations before optional hosted providers. Require explicit approval and a spending limit for external calls.

| Port | Input → output |
|---|---|
| Language model | Authorized context, schema and budget → structured draft, usage and finish reason |
| Embedder | Text spans and version → dimensioned vectors with model ID |
| Reranker | Query and permitted candidates → ranked candidate IDs and scores |
| OCR | Permitted page and locale → anchored text and uncertainty |
| Evidence classifier | Permitted span → labels and per-label scores |
| Graph model | Point-in-time permitted features → queue priority and uncertainty only |

## 6. Operational and feedback gates · WP5–WP7

Provisional P95 budgets are 300 ms for case metadata, 500 ms for reconciliation, 1 s for graph retrieval, 2 s for hybrid retrieval and 60 s end to end. Start with five concurrent investigations. Measure queue time, model time and total time independently. A 60 s model timeout alone does not ensure the total budget. Propagate a deadline with time reserved for verification and safe termination. Treat duplicate financial effects, unauthorized disclosure and future leakage as zero-tolerance test failures.

Development machine inventory at setup was Apple M4 Pro, 12 CPUs, 24 GiB memory and Python 3.14.2. Before choosing model sizes, measure cold load, peak memory, throughput, quality and latency for the same small permitted corpus on each viable local configuration. Repeat at concurrency one and five. Record hardware, settings, failures and sample counts. A reference-fixture timing cannot certify service targets.

Reviewers can accept, reject, override or request evidence. Capture linked revision, action, rationale, permitted citations and cause codes for extraction, missing evidence, entity resolution, policy selection, contradictions, unsupported reasoning, reconciliation or reviewer ambiguity. Quarantine feedback for independent adjudication and disagreement tracking. Exclude test cases, restricted records and unresolved feedback from training. Compare updated rules or models offline against the frozen baseline and safety gates. Promote only reviewed versions with a rollback path. No automatic online learning.
