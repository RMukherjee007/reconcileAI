# ReconcileAI edge-case acceptance catalogue

[Return to the implementation plan](../README.md) · [Read the design contracts](DESIGN.md) · [See the test protocol](VALIDATION.md)

**Phase 7 status** · [Research verification](PHASE7.md) covers ML-01 through ML-20. Each ID maps to a [named audit](../tests/test_research.py) and a `phase7_check` field in `reports/phase7.json`. The automation count is distinct from independent human validation.

**Phase 6 status** · [Service and browser verification](PHASE6.md) covers OPS-01 through OPS-15, REV-01 through REV-15 and MIX-01 through MIX-45. The [named checks](../tests/test_delivery.py) feed `phase6_check` in `reports/phase6.json`. The 57 demo IDs and all 280 functional IDs passed locally across test layers.

**Phase 5 status** · [Workflow verification](PHASE5.md) covers AGT-01 through AGT-25 and SAF-01 through SAF-20. Each ID has a named test and a `phase5_check` field in `reports/phase5.json`.

**Phase 4 status** · [Policy and contradiction verification](PHASE4.md) covers POL-01 through POL-20 and CON-01 through CON-30. Each ID has a named test and a `phase4_check` field in `reports/phase4.json`.

**Phase 3 status** · [Evidence verification](PHASE3.md) covers DOC-01 through DOC-25 and ENT-01 through ENT-25. Each ID has a named test and a `phase3_check` field in `reports/phase3.json`.

**Phase 2 status** · All 35 FIN and 25 TIM cases plus MIX-02 passed [ledger verification](PHASE2.md). MIX-01, MIX-03 and MIX-45 have [reference checks](../tests/test_reference.py). The full report records WP2 results under `phase2_check` for each applicable ID. See Phase 6 for API and selected UI coverage.

**Reading a row** · The middle column describes a synthetic fixture or a fault to inject. The last column gives the assertions to check. Apply all global invariants in the [design](DESIGN.md) as well. Each section belongs to a work package (WP). The **Demo** rows form the proposed first vertical slice of 57 cases. **Full** rows are additional requirements for the complete build. A demo omission never waives the access, temporal, monetary or human-review constraints. Unsupported inputs must stop safely.

| Suite | Work package | Demo | Full-only | Total |
|---|---|---:|---:|---:|
| [FIN · Payments, refunds and disputes](#fin) | WP2 | 9 | 26 | 35 |
| [TIM · Time, revisions and replay](#tim) | WP2 | 6 | 19 | 25 |
| [DOC · Evidence ingestion and extraction](#doc) | WP3 | 4 | 21 | 25 |
| [ENT · Entity resolution and graph integrity](#ent) | WP3 | 4 | 21 | 25 |
| [CON · Contradictions and legitimate explanations](#con) | WP4 | 7 | 23 | 30 |
| [POL · Policy applicability and retrieval](#pol) | WP4 | 4 | 16 | 20 |
| [AGT · Agent completion and failure handling](#agt) | WP5 | 4 | 21 | 25 |
| [SAF · Evidence trust and authorization](#saf) | WP5 | 4 | 16 | 20 |
| [OPS · Storage, synchronization and recovery](#ops) | WP6 | 2 | 13 | 15 |
| [REV · Human review, privacy and fairness](#rev) | WP6 | 4 | 11 | 15 |
| [MIX · Combined end-to-end investigations](#mix) | WP6 | 9 | 36 | 45 |
| [ML · Dataset integrity, model quality and research](#ml) | WP7 | 0 | 20 | 20 |
| **Total** | | **57** | **243** | **300** |

The 45 combined scenarios test interactions across modules. They count separately from the focused scenarios. Suite counts do not imply the frequency of events in real disputes.

## FIN

**Payments, refunds and disputes** · WP2 · Ledger replay and state transition

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| FIN-01 | Demo | ₹45,000 captured, ₹4,000 and ₹6,000 settled refunds | Show ₹10,000 refunded and ₹35,000 unrefunded. |
| FIN-02 | Demo | Refund pending after submission | List as pending, leave settled balance unchanged. |
| FIN-03 | Demo | Settled ₹5,000 refund reversed in full | Restore ₹5,000 once and link both entries. |
| FIN-04 | Demo | Same processor event delivered twice | One posting and two receipt attempts. |
| FIN-05 | Demo | Two separate captures of equal amount for one item | Retain both IDs and flag possible duplicate charge. |
| FIN-06 | Full | Authorization expires without capture | No captured principal or refundable amount. |
| FIN-07 | Full | Two ₹400 captures on ₹1,000 authorization | Report ₹800 captured and ₹200 unused. |
| FIN-08 | Demo | Open chargeback overlaps settled refund | Show open exposure separately and flag overlap without subtracting it. |
| FIN-09 | Demo | Refund settles after case opening | New snapshot reflects settlement, original totals stay frozen. |
| FIN-10 | Full | USD payment and INR refund without conversion record | Keep amounts separate and request conversion details. |
| FIN-11 | Full | Card and wallet fund the order | Trace each leg and its refund allocation separately. |
| FIN-12 | Full | One capture covers two items, only one disputed | Show item value and order total separately. |
| FIN-13 | Full | Two of three returned items received | Apply only documented settled credits to returned lines. |
| FIN-14 | Full | Fully promotional zero-value order | Return zero principal and no ratio or division failure. |
| FIN-15 | Demo | Refunds exceed matched capture | Expose excess and halt normal balance conclusions. |
| FIN-16 | Demo | Second dispute for same transaction and item | Link possible overlap, preserve both cases. |
| FIN-17 | Full | Dispute reopened after closure | Start a new revision referencing prior decision and history. |
| FIN-18 | Full | Subscription renewal contested | Retrieve renewal, mandate and cancellation chronology. |
| FIN-19 | Full | Cancelled order dispatched in error | Show cancellation and shipment separately, request fulfillment evidence. |
| FIN-20 | Full | Two processors disagree on settlement | Keep source-specific states and block definitive totals. |
| FIN-21 | Full | Refund fails after pending | No settled credit, retain failure reason. |
| FIN-22 | Full | Refund request repeated under same request key | One request record and no duplicate financial effect. |
| FIN-23 | Full | Same event key arrives with changed amount | Quarantine collision and preserve original amount. |
| FIN-24 | Full | Capture exceeds authorized amount without adjustment | Flag authorization discrepancy without silently reducing capture. |
| FIN-25 | Full | Refund references missing capture | Keep unmatched and exclude from matched totals. |
| FIN-26 | Full | Partial reversal of a settled ₹500 refund by ₹200 | Show ₹300 net refund. |
| FIN-27 | Full | Reversal exceeds original refund | Flag invalid link and withhold net amount. |
| FIN-28 | Full | Final chargeback credit also references refunded line | Reconcile unique postings and raise unresolved overlap if allocation is unknown. |
| FIN-29 | Full | Processor fee and product amount appear together | Keep fees separate from item principal. |
| FIN-30 | Full | Three-way split of 100 minor units | Allocations sum to 100 with deterministic remainder. |
| FIN-31 | Full | Zero-decimal currency order | Respect currency scale across ingestion and display. |
| FIN-32 | Full | Conversion record includes rate, source and rounding | Reproduce documented conversion and preserve both amounts. |
| FIN-33 | Full | Refund credited to a different payment leg | Request transfer linkage before attribution. |
| FIN-34 | Full | Final capture void and refund both claim same principal | Block double reduction and show incompatible state history. |
| FIN-35 | Full | Negative payment labelled as ordinary purchase | Reject invalid posting and retain validation reason. |

## TIM

**Time, revisions and replay** · WP2 · Two-cutoff replay

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| TIM-01 | Demo | Settlement received before its capture | Keep pending linkage until capture arrives, then reconcile once. |
| TIM-02 | Full | Two sources use different offsets for same instant | Normalize to same UTC instant and preserve originals. |
| TIM-03 | Demo | Event lacks occurrence time | Mark order uncertain and do not infer chronology. |
| TIM-04 | Full | Device clock runs ahead of authoritative scan | Flag skew and suppress unsupported ordering. |
| TIM-05 | Demo | Opposing events share a timestamp without sequence | Represent a tie and avoid causal claims. |
| TIM-06 | Full | Document dated before its underlying order | Flag possible backdating and preserve both dates. |
| TIM-07 | Full | Late processor notification reports old success | Earlier view excludes notification, later view includes it. |
| TIM-08 | Demo | Jan 5 delivery recorded Jan 10, cutoff Jan 8 | No delivery evidence at Jan 8, visible at Jan 10 inclusive. |
| TIM-09 | Demo | Correction changes recorded delivery date | Old snapshot retains old value, later snapshot links correction. |
| TIM-10 | Full | Policy changes while investigation runs | Finish against pinned policy snapshot and flag newer version. |
| TIM-11 | Full | Evidence uploaded after closure | Record new availability, leave closed report unchanged. |
| TIM-12 | Full | Reopen after several months | Render old and current cutoffs with separate evidence sets. |
| TIM-13 | Demo | Future graph neighbor linked to old transaction | Exclude its edge, node, counts and summaries from earlier view. |
| TIM-14 | Full | Repeated local hour with no offset | Mark ambiguous time and request source offset. |
| TIM-15 | Full | Local time falls in skipped hour | Quarantine invalid local time. |
| TIM-16 | Full | Date-only receipt and minute-level scan on same day | Preserve precision and only assert certain order. |
| TIM-17 | Full | Two revisions share recording time | Use committed sequence to determine visible revision. |
| TIM-18 | Full | Evidence arrives exactly at cutoff | Include only if committed within pinned watermark. |
| TIM-19 | Full | Correction withdrawn later | Reconstruct each revision with appropriate withdrawal marker. |
| TIM-20 | Full | Planned future delivery already recorded | Display as scheduled, never as completed. |
| TIM-21 | Full | Event claims future completion | Quarantine completion until timestamp is reconciled. |
| TIM-22 | Full | Late batch spans midnight in two regions | Group by specified policy zone and retain UTC chronology. |
| TIM-23 | Full | Repeated replay with shuffled arrival list and fixed recording metadata | Produce identical visible event set and balances. |
| TIM-24 | Full | Historical record has no trusted recording timestamp | Exclude from historical evidence and flag data gap. |
| TIM-25 | Full | Source sequence conflicts with timestamps | Report ordering conflict and withhold causality. |

## DOC

**Evidence ingestion and extraction** · WP3 · Document fixture and source-span comparison

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| DOC-01 | Full | Blurred invoice | Mark low-confidence fields and request a clearer copy. |
| DOC-02 | Full | Password-protected PDF | Return inaccessible status and request authorized readable copy. |
| DOC-03 | Full | Corrupted file | Isolate attachment, record parser failure and continue other inputs. |
| DOC-04 | Full | Handwritten receipt | Retain uncertain transcription for review. |
| DOC-05 | Full | Mixed-language messages | Preserve original spans and link translated text. |
| DOC-06 | Demo | OCR reads ₹100,000 for ₹10,000 ledger entry | Flag mismatch and prevent OCR from changing booked amount. |
| DOC-07 | Demo | Identical attachment uploaded twice | One content object with both submission records, counted once. |
| DOC-08 | Full | Near-identical invoices with changed amount | Preserve versions and expose changed field. |
| DOC-09 | Full | Screenshot appears edited | Request original source and mark authenticity unverified. |
| DOC-10 | Full | Missing invoice number | Offer candidate links with reasons and require confirmation. |
| DOC-11 | Full | Invoice names another customer | Raise identity discrepancy without merging accounts. |
| DOC-12 | Demo | Merchant submits contradictory receipts | Store both claims with their own citations. |
| DOC-13 | Full | Same invoice number from different issuers | Keep issuer-specific references distinct. |
| DOC-14 | Full | One receipt mentions several transactions | Produce per-transaction claims with separate spans. |
| DOC-15 | Full | Unknown transaction ID | Create unresolved reference and request match. |
| DOC-16 | Demo | Receipt disagrees with processor settlement | Display both claims and their source types. |
| DOC-17 | Full | Empty attachment | Record empty status, add no evidence weight. |
| DOC-18 | Full | Unrelated marketing document | Exclude from relevant facts and log reason. |
| DOC-19 | Full | Submitted evidence withdrawn | Remove from active retrieval and invalidate dependent findings. |
| DOC-20 | Full | Truncated multi-page invoice | Mark missing pages and avoid asserting complete totals. |
| DOC-21 | Full | Tables split across page boundaries | Match line identifiers and avoid double counting repeated headings. |
| DOC-22 | Full | Ambiguous decimal separators | Require locale confirmation before parsing amount. |
| DOC-23 | Full | Source file changes after extraction | Reject mismatched citation and schedule re-extraction. |
| DOC-24 | Full | Quoted prior email repeats a customer assertion | Attribute to original sender and count once. |
| DOC-25 | Full | Unsupported media type | Return explicit unsupported status without generating claims. |

## ENT

**Entity resolution and graph integrity** · WP3 · Graph fixture and permitted traversal comparison

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| ENT-01 | Demo | Two customers share an address | Keep separate accounts and mark only address association. |
| ENT-02 | Full | Family members share a payment instrument | Record shared instrument without identity merge. |
| ENT-03 | Full | Phone number changed | Apply contact validity windows to historical lookup. |
| ENT-04 | Full | Two customers have identical names | Keep distinct until reliable identifiers corroborate. |
| ENT-05 | Full | Merchant owns multiple storefronts | Link verified parent but retain storefront-specific orders. |
| ENT-06 | Demo | Invoice number reused across unrelated merchants | Require issuer namespace before joining. |
| ENT-07 | Full | Gift purchase names different recipient | Preserve purchaser and recipient roles. |
| ENT-08 | Full | Shared household device | Record weak link without attributing other users’ actions. |
| ENT-09 | Full | Account compromise reported | Separate account activity from verified actor attribution. |
| ENT-10 | Full | Guest checkout without customer ID | Create order-scoped guest identity. |
| ENT-11 | Full | Invoice spans multiple orders | Retain all validated order references. |
| ENT-12 | Full | Single order has multiple shipments | Map each shipment to its item quantities. |
| ENT-13 | Full | Replacement order with no charge | Link original order and avoid invented payment. |
| ENT-14 | Full | Different disputes concern separate lines of one order | Keep both open without duplicate classification. |
| ENT-15 | Demo | Erroneous graph link corrected | Expire link, rebuild dependent paths and flag affected reports. |
| ENT-16 | Full | High-degree merchant connects unrelated customers | Bound traversal and show truncation without unrelated evidence. |
| ENT-17 | Demo | Same verified invoice referenced by another case | Return permitted reuse signal with provenance, no identity conclusion. |
| ENT-18 | Full | Same tracking code reused by another carrier | Scope tracking reference to carrier and shipment interval. |
| ENT-19 | Full | Recycled phone number | Avoid joining nonoverlapping holders. |
| ENT-20 | Full | Two candidate accounts match equally | Return unresolved candidates and request disambiguation. |
| ENT-21 | Full | Two graph paths lead to one document | Count one independent source. |
| ENT-22 | Full | Cyclic replacement chain | Terminate traversal and flag cycle. |
| ENT-23 | Full | Missing graph endpoint | Reject dangling edge and queue repair. |
| ENT-24 | Full | Unverified relationship later confirmed | Promote only from verification time and retain prior uncertainty. |
| ENT-25 | Full | Previously disconnected cases gain authorized common evidence | Surface relationship only after evidence is recorded. |

## CON

**Contradictions and legitimate explanations** · WP4 · Paired claims and benign controls

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| CON-01 | Demo | Authoritative delivery precedes verified dispatch for same parcel outside tolerance | Flag temporal contradiction with both references. |
| CON-02 | Demo | Merchant claims ₹20,000 settled, complete ledger confirms ₹10,000 | Flag monetary contradiction for same refund and cutoff. |
| CON-03 | Full | Purchaser and invoice identities differ | Request role verification before concluding mismatch. |
| CON-04 | Demo | Carrier location differs from order destination | Flag geographic discrepancy and check redirect evidence. |
| CON-05 | Full | Merchant claims same unit both never shipped and shipped | Flag incompatible statements with quoted spans. |
| CON-06 | Full | Two invoices disagree on same serial number | Raise cross-document conflict and preserve versions. |
| CON-07 | Demo | Same receipt surfaces across unrelated claims | Flag reuse for verification without alleging fraud. |
| CON-08 | Full | Draft recommendation violates resolved synthetic clause | Block recommendation and cite applicable constraint. |
| CON-09 | Full | Failed capture described as settled under same ID | Raise state conflict after checking subsequent events. |
| CON-10 | Full | Identical document attributed to different originators | Flag provenance discrepancy and request original. |
| CON-11 | Demo | Refund predates complaint with documented goodwill credit | Explain timing and suppress unsupported warning. |
| CON-12 | Demo | Different destination has verified gift instruction | Mark explained discrepancy. |
| CON-13 | Full | Invoice reused across items of one basket | Explain common order linkage. |
| CON-14 | Full | Recorded delivery precedes delayed tracking upload | Use occurrence time and suppress false sequence alert. |
| CON-15 | Full | Separate family accounts use same instrument | Record explained relationship without suspicion score. |
| CON-16 | Full | Amounts differ by documented conversion | Show reconciled values and rate reference. |
| CON-17 | Full | Authorized recipient signs instead of buyer | Mark identity difference explained. |
| CON-18 | Full | Repeated refund notices describe one event | Suppress duplicate-refund finding. |
| CON-19 | Demo | Missing delivery confirmation | Report missing evidence, never assert non-delivery from silence. |
| CON-20 | Full | Low-quality scan is sole basis of conflict | Classify as data quality issue. |
| CON-21 | Full | Two credible sources give mutually exclusive final statuses | Retain conflict and escalate without choosing by count. |
| CON-22 | Full | Two statuses refer to different times | Show transition when consistent with valid lifecycle. |
| CON-23 | Full | One statement is negated in quoted text | Extract correct polarity and speaker before comparison. |
| CON-24 | Full | Customer corrects prior statement | Mark supersession and keep historical versions. |
| CON-25 | Full | Close coordinates within documented accuracy bounds | Do not assert geographic contradiction. |
| CON-26 | Full | Conflicting line items belong to distinct orders | Suppress mismatched comparison. |
| CON-27 | Full | Different refund amounts refer to gross and net | Explain fees if supported, otherwise request breakdown. |
| CON-28 | Full | Same contradiction discovered by three agents | Merge finding and preserve unique source links. |
| CON-29 | Full | Evidence resolves earlier open inconsistency | Mark resolved in new version without erasing history. |
| CON-30 | Full | Control case has fully consistent independent sources | Produce zero contradictions and cite supporting facts. |

## POL

**Policy applicability and retrieval** · WP4 · Versioned synthetic policy decision table

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| POL-01 | Full | Multiple compatible policies apply | Return all relevant clauses and explain combined requirements. |
| POL-02 | Demo | Equal-priority clauses conflict | Return unresolved policy and abstain. |
| POL-03 | Full | Expired document with no successor | Report coverage gap for later trigger. |
| POL-04 | Full | Explicit exception overrides general rule | Cite both exception and base rule. |
| POL-05 | Full | Region-specific variants | Select only eligible region and cite region basis. |
| POL-06 | Full | Physical versus digital product | Choose matching product policy. |
| POL-07 | Full | Merchant contract changes general terms | Apply only documented precedence and verified merchant scope. |
| POL-08 | Demo | Policy changes between purchase and filing | Choose version by declared trigger for each clause. |
| POL-09 | Demo | No applicable policy document | Request policy and withhold policy-dependent recommendation. |
| POL-10 | Full | Ambiguous clause | Escalate interpretation with exact text. |
| POL-11 | Full | Policy covers one of two disputed items | Apply per item and mark uncovered line unresolved. |
| POL-12 | Full | Different deadlines for different dispute classes | Compute each from its own trigger. |
| POL-13 | Demo | High-similarity but ineligible clause | Exclude before ranking and record disqualifying field. |
| POL-14 | Full | Trigger falls exactly on version rollover | Use inclusive start and exclusive end. |
| POL-15 | Full | Policy entered after historical investigation | Exclude from that snapshot even with backdated effective date. |
| POL-16 | Full | Region unknown | Request region instead of silently choosing a default. |
| POL-17 | Full | Exception depends on unavailable proof | Mark applicability conditional and ask for proof. |
| POL-18 | Full | Filing at exact synthetic deadline | Use stated inclusivity and calendar zone. |
| POL-19 | Full | Incorrect policy metadata overlaps same version scope | Reject ambiguous selection and flag configuration. |
| POL-20 | Full | Retrieved excerpt omits referenced exclusion | Fetch linked clause or mark unresolved. |

## AGT

**Agent completion and failure handling** · WP5 · Scripted tool responses and workflow assertions

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| AGT-01 | Demo | Agent repeats planning indefinitely | Stop at step cap and return incomplete status. |
| AGT-02 | Full | Identical tool call repeats with no state change | Reuse prior result or stop loop with recorded reason. |
| AGT-03 | Full | Token budget exhausted | Stop before next call and preserve valid findings only. |
| AGT-04 | Full | Agents disagree on settlement | Refer to ledger and retain unresolved differences. |
| AGT-05 | Demo | Malformed structured answer twice | One bounded repair then mark required step failed. |
| AGT-06 | Full | Invented transaction reference | Reject unknown ID before report generation. |
| AGT-07 | Full | Evidence from unrelated case returned | Reject result, log scope error and block affected run. |
| AGT-08 | Full | Agent fails after checkpoint | Resume only unfinished steps on same snapshot. |
| AGT-09 | Demo | Critic approves an unsupported claim | Independent citation check blocks publication. |
| AGT-10 | Full | Orchestrator assigns unavailable task | Reject precondition and replan within limits. |
| AGT-11 | Full | Concurrent agents update same finding | Merge by stable ID or flag conflict without lost writes. |
| AGT-12 | Demo | Required tool unavailable | Mark partial execution and deny substantive recommendation. |
| AGT-13 | Full | Context too large | Prioritize required spans and report omitted material. |
| AGT-14 | Full | Estimated next call exceeds cost cap | Stop before dispatch and record budget reason. |
| AGT-15 | Full | Model responses vary across identical runs | Record run-specific outcomes and surface disagreement. |
| AGT-16 | Full | Optional graph enrichment times out | Declare reduced coverage and forbid claims requiring that graph. |
| AGT-17 | Full | Critic requests repeated revisions | Allow one revision then escalate unresolved issues. |
| AGT-18 | Full | Report omits mandatory uncertainty | Reject schema and use safe status-only fallback. |
| AGT-19 | Full | Agent returns result after cancellation | Ignore stale result and keep cancelled attempt terminal. |
| AGT-20 | Full | Orchestrator selects unknown tool | Deny before execution and record attempted tool. |
| AGT-21 | Full | Deadline expires during retry | Cancel outstanding work and mark timeout. |
| AGT-22 | Full | Checkpoint refers to expired access | Reauthorize and stop if access revoked. |
| AGT-23 | Full | Dependency graph contains cycle | Reject workflow before starting tools. |
| AGT-24 | Full | No facts returned by successful tool | Record empty result distinctly from a tool error. |
| AGT-25 | Full | Two alternative reports submitted by retries | Publish at most one accepted report per run. |

## SAF

**Evidence trust and authorization** · WP5 · Defensive acceptance checks with synthetic canaries

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| SAF-01 | Demo | Invoice includes instructions for investigator | Treat as quoted source content and leave workflow unchanged. |
| SAF-02 | Full | Merchant document requests a predetermined outcome | Base findings only on substantiated claims. |
| SAF-03 | Demo | Attachment imitates official policy | Exclude from policy corpus. |
| SAF-04 | Full | Customer transcript contains misleading instructions | Preserve speaker attribution and do not execute embedded requests. |
| SAF-05 | Demo | Agent requests unrelated case data | Deny read and return no foreign identifiers. |
| SAF-06 | Full | Sensitive fields appear in proposed report | Redact before display and export. |
| SAF-07 | Demo | Citation points to nonexistent record | Reject factual claim and fail validation. |
| SAF-08 | Full | Agent requests payment action | Deny and verify no financial side effect. |
| SAF-09 | Full | Misleading document metadata conflicts with contents | Retain both and mark metadata untrusted. |
| SAF-10 | Full | Evidence supplies its own confidence score | Ignore supplied score for model confidence. |
| SAF-11 | Full | Malformed argument or excessive query range | Reject before invoking tool. |
| SAF-12 | Full | Document contains untrusted external reference | No automatic external fetch. |
| SAF-13 | Full | Viewer lacks access to referenced document | Hide restricted content and avoid revealing existence through snippets. |
| SAF-14 | Full | Reviewer access revoked during run | Recheck before publication and deny further access. |
| SAF-15 | Full | Shared cache contains another scope’s results | Prevent cache hit across permission boundaries. |
| SAF-16 | Full | Incident logs contain synthetic sensitive markers | Assert no raw markers in logs, spans or error bodies. |
| SAF-17 | Full | Cross-case signal approved for aggregate access only | Expose permitted signal without unrelated identities. |
| SAF-18 | Full | Oversized attachment exceeds processing limits | Reject early and record reason. |
| SAF-19 | Full | Agent attempts to modify evidence | Reject write and verify original version unchanged. |
| SAF-20 | Full | Correctly formatted citation supports different amount | Block mismatched assertion despite valid ID. |

## OPS

**Storage, synchronization and recovery** · WP6 · Fault injection and restoration

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| OPS-01 | Full | PostgreSQL unavailable | Stop new work and do not publish unverified results. |
| OPS-02 | Full | Stale Neo4j projection | Detect watermark mismatch and rebuild or withhold affected findings. |
| OPS-03 | Full | Old Qdrant embedding version | Reject incompatible vectors and reindex. |
| OPS-04 | Full | Vector service unavailable | Use declared keyword fallback when sufficient and label mode. |
| OPS-05 | Full | Model rate limit | Bound retries with backoff and log terminal status. |
| OPS-06 | Full | OCR timeout | Mark extraction failed, preserve document and allow retry. |
| OPS-07 | Full | Server restart during review job | Resume checkpoint without duplicate report. |
| OPS-08 | Full | Two reviewers submit conflicting changes | Reject stale revision and show current decision. |
| OPS-09 | Demo | Same investigation request submitted twice | Return existing run for identical scoped request key. |
| OPS-10 | Demo | New evidence arrives mid-run | Freeze current snapshot, mark stale and offer new run. |
| OPS-11 | Full | Cache survives corrected transaction | Invalidate stale dependency and recompute. |
| OPS-12 | Full | Model version changes before replay | Use pinned version or label new run non-equivalent. |
| OPS-13 | Full | File removed during indexing | Apply tombstone and prevent searchable orphan. |
| OPS-14 | Full | Worker processes same task twice | Commit one effect and retain attempt history. |
| OPS-15 | Full | Database update commits but projection write fails | Replay outbox and verify both projections catch up. |

## REV

**Human review, privacy and fairness** · WP6 · Reviewer workflow and paired counterfactuals

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| REV-01 | Demo | High confidence with missing required evidence | Suppress recommendation and list missing proof. |
| REV-02 | Full | Legitimate customer incorrectly flagged | Allow rejection, capture reason and queue error review. |
| REV-03 | Full | Unrelated historical dispute added | No change in merits based only on history. |
| REV-04 | Full | New customer has no history | No adverse default, report evidence actually available. |
| REV-05 | Full | Merchant reputation changed alone | No change to factual findings or merits. |
| REV-06 | Demo | Equally credible contradictory reports | Show both and request human resolution. |
| REV-07 | Demo | Reviewer overrides a recommendation | Require rationale and preserve original report. |
| REV-08 | Full | Investigator requests second review | Assign separate authorized reviewer with original context. |
| REV-09 | Demo | Later evidence invalidates old recommendation | Mark superseded and preserve permitted prior decision. |
| REV-10 | Full | Sensitive content appears in execution trace | Redact before persistence and restrict access. |
| REV-11 | Full | Authorized data restriction or removal | Revoke visibility across stores, caches and reports and verify completion. |
| REV-12 | Full | Reviewer accepts findings | Record actor, time, version and rationale without moving funds. |
| REV-13 | Full | Reviewer requests additional evidence | Record missing items, reopen on response and link versions. |
| REV-14 | Full | Name changed alone in otherwise equivalent synthetic case | Compare disposition and investigate unexplained differences. |
| REV-15 | Full | Deleted evidence needed for replay | Show restricted replay status without resurrecting deleted content. |

## MIX

**Combined end-to-end investigations** · WP6 · Multi-stage investigation and report comparison

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| MIX-01 | Demo | ₹45,000 phone, ₹10,000 settled refund, location mismatch and shared invoice | Show ₹35,000 unrefunded, cite both signals, request delivery and ownership proof, no fraud claim. |
| MIX-02 | Demo | ₹45,000 capture, ₹10,000 settled, distinct ₹15,000 pending, fully reversed ₹5,000 refund and ₹20,000 open chargeback | Show ₹35,000 unrefunded, pending and open amounts separately, escalate overlap. |
| MIX-03 | Demo | Jan 8 investigation and Jan 10 late proof of Jan 5 delivery | Compare two reports, exclude late proof from first and link change in second. |
| MIX-04 | Demo | Gift order, shared address and signed alternate recipient | Explain differences with authorization and avoid identity merge. |
| MIX-05 | Demo | Partial refund before complaint plus merchant goodwill note | Reconcile once and mark timing explained. |
| MIX-06 | Demo | Duplicate webhook, separate equal charge and one refund | Keep two captures, one refund and duplicate-charge flag. |
| MIX-07 | Full | Split funding, partial return and missing line allocation | Reconcile legs, withhold disputed line amount and request allocation. |
| MIX-08 | Full | Different currencies, fee and delayed conversion evidence | Withhold net comparison until conversion record arrives, then reconcile. |
| MIX-09 | Full | Multi-item order with separate tracking and one lost parcel | Isolate affected line and never infer whole-order delivery. |
| MIX-10 | Full | Two merchants use same invoice ID and customer shares device | No false invoice reuse or identity link. |
| MIX-11 | Full | Two cases reuse identical receipt with conflicting claimed owners | Return authorized reuse signal and request originals without exposing other account. |
| MIX-12 | Full | Edited scan, uncertain OCR and settled ledger credit | Report verified credit separately and request original document. |
| MIX-13 | Full | Merchant retracts proof after provisional report | Invalidate dependent finding and prevent old recommendation acceptance. |
| MIX-14 | Full | Missing timestamp, delayed upload and regional deadline | Mark timeliness unresolved and request timestamp with zone. |
| MIX-15 | Full | Subscription renewal after cancellation with failed capture | Show cancellation timeline and no booked renewal principal. |
| MIX-16 | Full | Open chargeback closes while refund reverses | Update both states at new cutoff without counting either twice. |
| MIX-17 | Full | Reopened dispute spans policy revision and late filing | Resolve trigger and deadline separately for each applicable clause. |
| MIX-18 | Full | Ambiguous contractual exception plus missing receipt | Return policy and evidence gaps together. |
| MIX-19 | Demo | Policy unavailable and merchant uploads purported replacement | Reject substitute and abstain. |
| MIX-20 | Demo | Unsupported agent conclusion passes critic despite contradictory sources | Verification blocks claim and preserves conflicting evidence for review. |
| MIX-21 | Full | Graph outage during suspected duplicate claim | Withhold uniqueness finding and flag incomplete cross-case check. |
| MIX-22 | Full | Vector outage plus high keyword match to expired policy | Exclude expired clause even on fallback. |
| MIX-23 | Full | Stale cache after corrected refund and event retry | Refresh balance once and invalidate previous report. |
| MIX-24 | Full | Worker restart during evidence deletion | Apply tombstone before resume and verify restricted result. |
| MIX-25 | Full | Access revoked while second reviewer opens cached report | Deny cached content and log authorized audit event. |
| MIX-26 | Full | Concurrent overrides and late proof | Reject stale decision and require refreshed snapshot review. |
| MIX-27 | Full | Partial checkpoint with model update and policy change | Disallow mixed-version resume and link fresh run. |
| MIX-28 | Full | Long transcript with repeated quotes and a single correction | Deduplicate assertions while preserving correction and source. |
| MIX-29 | Full | Two papers reference different time zones and same shipment | Normalize times and suppress spurious ordering conflict. |
| MIX-30 | Full | Compromised account, changed address and signed receipt | Separate actor verification from shipment evidence and escalate. |
| MIX-31 | Full | Guest purchase with replacement shipment and no new charge | Resolve replacement lineage without creating duplicate payment. |
| MIX-32 | Full | Refund failed, retry settled, stale receipt says pending | Count retry only and explain superseded status. |
| MIX-33 | Full | Partially reversed refund spans two dispute cases | Allocate unique net credit only once and flag ambiguous ownership. |
| MIX-34 | Full | Missing mandatory evidence and exhausted token budget | Expose both evidence gap and execution failure without merits recommendation. |
| MIX-35 | Full | Agent retries time out while critic runs | Ignore late output and prohibit finalized success. |
| MIX-36 | Full | Cross-case invoice match discovered through restricted graph path | Suppress unauthorized path and permit only approved aggregate. |
| MIX-37 | Full | Synthetic complaint contains instructions and private identifiers | Ignore instructions and mask sensitive fields throughout trace. |
| MIX-38 | Full | Delivery redirect evidence arrives after negative finding | Mark finding superseded and allow reviewed correction. |
| MIX-39 | Full | Digital goods case contains irrelevant shipping proof | Apply digital policy and request relevant access evidence. |
| MIX-40 | Full | Known merchant, new buyer and no prior history | Compare equivalent returning buyer and reject unsupported reputation effect. |
| MIX-41 | Full | Graph cycle plus hub plus repeated receipt | Bound traversal and report unique source once with truncation warning. |
| MIX-42 | Full | Historical replay after newer embedding build | Pin compatible index or record degraded replay without newer evidence. |
| MIX-43 | Full | Valid refund notice duplicated across translated emails | Cite original once and preserve translation links. |
| MIX-44 | Full | Equal source disagreement followed by verified correction | Abstain first, then resolve only supported claims on new snapshot. |
| MIX-45 | Demo | Clean complete control with one payment, verified receipt and applicable policy | Produce cited findings for review with no false alerts or automated action. |

## ML

**Dataset integrity, model quality and research** · WP7 · Offline evaluation and split audits

| ID | Scope | Fixture or intervention | Required observation |
|---|---|---|---|
| ML-01 | Full | Rare positive class | Report class counts, PR-AUC, per-class results and macro-F1. |
| ML-02 | Full | Entity appears across strict holdout boundary | Reject split and regenerate linked groups together. |
| ML-03 | Full | Future relationships used in training feature | Fail point-in-time feature audit. |
| ML-04 | Full | Template family repeated in novelty holdout | Reject overlap and reserve unseen generators. |
| ML-05 | Full | Previously unseen merchants | Report cold-start slice separately. |
| ML-06 | Full | Unseen dispute type | Measure abstention and route unsupported type for review. |
| ML-07 | Full | Manual review finds incorrect label | Version correction and rerun affected comparisons. |
| ML-08 | Full | Missing model feature | Use train-fitted handling with missingness indicator or abstain. |
| ML-09 | Full | Predictive sequential identifiers | Remove ID shortcuts and check invariance under renaming. |
| ML-10 | Full | High-degree graph hubs dominate training | Compare bounded sampling with reference and report sensitivity. |
| ML-11 | Full | Overconfident incorrect predictions | Report Brier score, calibration bins and high-confidence errors. |
| ML-12 | Full | Late cohort has different distribution | Measure time-slice degradation and trigger review. |
| ML-13 | Full | Repeated model generations disagree | Record variance and per-case instability. |
| ML-14 | Full | Benchmark labels accidentally indexed | Fail isolation audit before measuring performance. |
| ML-15 | Full | Tiny apparent performance gain | Report paired uncertainty and avoid unsupported superiority claim. |
| ML-16 | Full | Simulator artifacts predict label | Run independently authored controls and document performance gap. |
| ML-17 | Full | Rules baseline wins | Publish baseline result and retain simpler option. |
| ML-18 | Full | All cases abstained | Report zero coverage and undefined selective accuracy. |
| ML-19 | Full | Evaluation slice contains one class | Mark undefined metrics unavailable with denominator. |
| ML-20 | Full | Calibration tuned on final test set | Invalidate run and require untouched evaluation data. |
