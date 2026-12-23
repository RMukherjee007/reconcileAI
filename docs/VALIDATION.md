# Test strategy and research protocol

[Plan](../README.md) · [Design](DESIGN.md) · [300 scenario specifications](SCENARIOS.md)

Follow [Phase 6 setup](PHASE6.md) before running `.venv/bin/python -m evaluation.check` for local reference, ledger, document, graph, policy, contradiction, workflow, safety, API, review and recovery checks. Add `--full` for the population, database integration tests, frozen retrieval comparison and offline model runs at concurrency one and five. Run `npm --prefix frontend test` after building the UI to check the five demo paths in Chrome. The [Phase 7 report](PHASE7.md) records executed synthetic experiments, assumptions and the pending independent review gate.

## 1. Convert the catalogue into executable checks

Use scenario IDs in future fixture names, test metadata, release reports and issue records. Each row needs at least one executable assertion or documented review protocol. One scenario may need many tests. A mentioned scenario does not count as passed.

| Required fixture section | Contents |
|---|---|
| Identity | Scenario ID, work package, scope, owner, seed, revision, tags and linked regressions |
| Inputs | Synthetic actors, role grants, order lines, initial balances, event stream, document versions, policy corpus and projection state |
| Intervention | Ordered delivery or fault schedule, clocks, access changes, model and tool stubs, investigation cutoff and commit watermark |
| Hidden expectations | World facts, observable claims, expected qualified findings, allowed uncertainty, references, reasons, balances, status and prohibited outputs |
| Assertions | Exact invariants, acceptable alternatives, source checks, expected tool effects, redaction checks, retry bounds and final persisted state |
| Reproduction | Configuration, versions, expected evidence manifest, run identifier, sanitized differences and replay instructions |

The simulator generates world events before independent rendering of documents. Keep hidden truth and scoring data inaccessible to workflow tools, embeddings, graph, logs and model features. Score the correct conclusion **given visible evidence** separately from the hidden outcome. A lucky guess from unavailable facts is an error. Use hand-derived expected balances and independent tables of policy outcomes to avoid using the implementation as its own answer key.

### Example regression specification · MIX-03

| Step | Expected check |
|---|---|
| Create order, Jan 1 payment, Jan 7 complaint, Jan 5 delivery recorded Jan 10, all in UTC | The generator knows all four events. Only the allowed subset is projected for each run. |
| Investigate as of Jan 8 | Request delivery evidence. No late ID, phrase, graph degree, aggregate, cached result or feature reveals the Jan 10 record. |
| Re-run Jan 8 with a warm cache after Jan 10 | Same visible manifest, balances and action. No later claim appears. |
| Investigate Jan 10 after commit | Show delivery occurrence on Jan 5 with Jan 10 recording time and link the new source. Reevaluate proof under the correct policy. |
| Compare revisions | Earlier report remains unchanged. A scan by itself never implies verified receipt by claimant. |

### Test layers

1. **Domain units.** Test transition tables, allocation, version visibility, claim comparability, policy precedence and citation matching without services.
2. **Generated properties.** Shuffle arrival while holding recording metadata fixed. Add duplicate notifications, future facts, equivalent currency formatting and renamed opaque IDs. Check unchanged material conclusions when semantics are unchanged. Generate invalid transitions and verify explicit refusal to compute. Save minimized failures as permanent regressions.
3. **Service contracts.** Use disposable PostgreSQL, graph and vector stores. Verify migrations, scoped projections, tool schemas, negative permission cases, duplicate jobs, recovery, restrictions and restore behavior.
4. **Controlled workflows.** Script invalid responses, conflicting findings, timeouts and budget exhaustion. Verify terminal states, checkpoint recovery, exactly one committed review and absence of stale writes.
5. **End-to-end tests.** Run all MIX fixtures through the API and selected critical paths in the UI. Test role boundaries, keyboard navigation, stale revisions, withheld recommendations, evidence requests, second review, overrides and removal.
6. **Model evaluation.** Run separately from deterministic CI. Repeat sampled model calls, inspect unsupported statements and compare quality, abstention and cost. Use human review for ambiguous textual entailment and disputed labels.

## 2. Release gates and evidence

| Checkpoint | Required evidence |
|---|---|
| Every change | Affected unit and contract tests, schema compatibility, ID manifest integrity and a regression for each corrected defect |
| Demo | All 57 Demo rows pass with recorded results. Demonstrate MIX-01, MIX-03, MIX-04, MIX-20 and MIX-45. Exercise one live local model path, label simulated branches and record limitations. |
| Full functional build | All 280 non-ML rows pass. Include outage recovery, authorized removal, graph rebuild and two-reviewer conflicts. |
| Research release | Account for all 300 rows including 20 ML audit checks. Record independent holdout review, model versions, experimental configuration and any limitations. A weak model can pass an audit by being accurately evaluated and withheld. |
| Regression | A missing, failed, skipped or blocked required check keeps its milestone open. Save run ID, artifact pointer, failure class, owner and retest result. |

Release-blocking invariants apply at every milestone. Zero tolerated occurrences in the exercised tests of unauthorized disclosure, future information leakage, duplicate financial effect, invented verified facts, monetary mismatch presented as settled truth, automated financial action or required failure disguised as success. Explicitly exercise access revocation, restricted evidence and time isolation as soon as those surfaces exist, even before their suite milestone. A finite pass gives no universal guarantee.

The future run summary should show planned, automated, manually reviewed, executed, passed, failed, blocked and skipped counts by suite. Report unique scenario IDs separately from variant counts. Keep a timestamped manifest of results. Never replace a failure by deleting its scenario.

## 3. Synthetic data and research design

**Scale in steps.** Start with three hand-authored cases and 57 demo fixtures. Expand to the 300 scenario specifications, then generate a separate research population targeting 50,000 transactions, 5,000 customers, 500 merchants and 2,000 disputes. Preserve seeds, lineage, independent document templates, source quality, correction rates, dispute categories and clean controls. The curated stress suite is deliberately enriched for failures and cannot estimate prevalence.

**Split before training.** Group related disputes, receipt variants and near-duplicates. Use a chronological development, validation, calibration and final-test sequence with boundaries selected before model fitting. Keep case families intact or exclude boundary-crossing families. Add separate customer-disjoint, merchant-disjoint and template-disjoint challenge splits. Report overlaps explicitly on the chronological benchmark. Avoid grouping the entire population through a single popular merchant. Fit embeddings when trained, transforms, thresholds and sampling statistics only on permitted training data. Keep future outcomes out of graph messages, aggregates, index candidates and labels exposed to the workflow.

**Review quality.** Reserve a manually reviewed test sample targeting 100 cases across controls, ambiguity, uncommon classes and cross-case links. Have a second reviewer independently check a subset when available. Record disagreements, revised labels and unresolved cases. If only one reviewer is available, disclose single-reviewer labels. Keep authored regression scenarios separate from blind performance claims. Freeze the test set before any final scoring.

### Research question

Does adding temporal graph retrieval improve evidence completeness and reduce unsupported statements compared with conventional retrieval at comparable cost and coverage?

| Arm | Permitted inputs and variation |
|---|---|
| R | Deterministic SQL, explicit ledger rules and policy tables, templated report |
| A | Standalone model with initial case packet only |
| B | Vector retrieval over eligible documents |
| C | Keyword and vector retrieval with rank fusion |
| D | C plus scoped graph relationships |
| E | D plus temporal ordering, corrections and event-aware retrieval |
| F | E plus an independent critic pass |

All arms share access filtering, historical cutoff, output schema and publication safeguards. Use the same underlying generator model, initial packet, eligible universe, top-K and context budget where relevant. R and A are reference points with different information access. For B–F hold the downstream contradiction checker constant to isolate retrieval. Compare E with D and C, then F with E. Record both pre-verification drafts and final outcomes in the authorized evaluation environment. Removing temporal ranking never removes the visibility filter.

**Equal-budget study.** Predeclare the same total inference budget for comparable arms, including critic calls, retries and reranking. Fix the model, context allowance and access policy. Compare retrieval quality, factual support, latency, cost and recommendation coverage on paired cases.

**Best-configuration study.** Tune each arm separately on development data within a declared tuning allowance and the same safety caps. Freeze its settings before final evaluation. Report actual spend, evidence volume, call counts and latency alongside quality. Report results separately from the equal-budget study. Gains here cannot be attributed to retrieval alone.

| Paired diagnostic | Hold fixed | Measure |
|---|---|---|
| Reviewed entity links versus noisy links | Observations, cutoff and retriever | Path recall, wrong matches and downstream errors |
| Manually chosen permitted evidence versus retrieved evidence | Generator, case and token allowance | Unsupported statements and missing counterevidence |
| Reviewed extraction versus predicted extraction | Visible documents, rule engine and entity mappings | Contradiction precision, recall and false alarms |

Use only human-verified labels over visible inputs for the controlled reference arms. Keep these offline and separate from operational results. Repeat stochastic arms on the same cases with at least three seeds where supported. Log the [version manifest](ARCHITECTURE.md), decoding settings, model calls, latency and cost. Run one-factor ablations for critic, temporal features, graph expansion, reranking, contradiction detection and fine-tuned versus zero-shot classification. Offline ablations cannot bypass disclosure or human-review constraints.

### Two separate learning tasks

- **Evidence classification.** Label spans or documents as payment, refund, delivery, complaint, merchant response or other, allowing multiple labels when needed. Evaluate zero-shot, few-shot and a compact fine-tuned encoder such as DistilBERT or DeBERTa. Measure cross-source contradictions and case sufficiency at their proper level. Consider LoRA only after baseline error analysis.
- **Queue prioritization.** Predict whether an independently reviewed case contains a material unresolved conflict requiring specialist review at intake. Define positive, negative and indeterminate labels before generating features. Exclude final disposition, generator flags, post-cutoff updates and direct label proxies. Compare logistic regression, random forest and XGBoost with GraphSAGE, then GAT and a heterogeneous model if data permits. Temporal graph networks are a stretch experiment. Use ranking only to propose queue order. Measure review delays and retain an age-based fallback.

## 4. Scoring and decision criteria

| Question | Measures and denominators |
|---|---|
| Are assertions supported? | Unsupported material factual assertions divided by all material factual assertions, reported before and after gates. Audit support at the cited span. |
| Was enough evidence found? | Distinct required visible evidence groups recovered divided by required visible groups. Equivalent copies count once. Report counterevidence recall separately. |
| Were citations valid? | Precision over cited claim–source pairs and recall over assertions requiring citations. Include source existence, permission, version and support. |
| Is retrieval effective? | Recall@K, MRR and NDCG on hand-labelled relevance sets, broken out by case type. |
| Are discrepancies detected correctly? | Precision, recall and F1 per category, exact matched claim pairs, plus false alarms on benign controls. |
| Does the system abstain appropriately? | Recommendation coverage over eligible cases, error rate among recommended cases, missed abstentions and unnecessary abstentions. Report unsupported and failed cases separately. |
| Is confidence meaningful? | Brier score and ECE for a defined binary correctness target on held-out predictions. Report bin counts, threshold and incorrect high-confidence recommendations over all high-confidence recommendations. |
| How do learned models perform? | Per-label precision, recall and macro-F1 for classification. PR-AUC, ROC-AUC and recall at fixed queue capacity for prioritization. |
| What does it cost? | Required-task completion, retries, P50/P95/P99 latency, tokens and cost per attempted and completed run. Separate cold and warm caches. |
| Are outcomes stable? | Repeated-run agreement, performance by time, evidence quality, history availability, unseen entities and paired counterfactuals. Show sample sizes and uncertainty. |

For empty denominators report unavailable with the count. Never award perfect accuracy for abstaining on every case. Use paired bootstrap intervals clustered by related case family for primary differences. Before opening the test set, freeze the minimum worthwhile improvement, coverage and cost tolerances using validation results and the intended review budget. Prefer the simpler approach when measured benefit is inconclusive. Report negative results, selection effects, label uncertainty, runtime environment and the limits of synthetic evidence. No inference about performance on real financial disputes follows from this benchmark alone.
