# Phase 7 · Offline research and model comparison

[Plan](../README.md) · [Audit cases](SCENARIOS.md#ml) · [Review kit](../review/phase7/) · [Experiment code](../evaluation/research/) · [Scoring protocol](VALIDATION.md)

## Decision

**Retain deterministic investigation and human queue ownership.** In this synthetic experiment, temporal ranking retrieved more counterevidence than hybrid search. It made no difference to overall evidence recall at four results. The deterministic reference covered more cases, used the complete authorized evidence, and required no language-model calls. It has an information advantage. The retrieval comparison of interest is E versus C and D.

The project has automated checks for 300 catalogue entries. The 20 research checks audit methodology and failure handling. They permit a weak model to be measured and withheld. **The human evaluation gate remains open.** The reserved 100 packets have no human annotations. The dashboard uses its existing review workflow. No offline priority score is served to reviewers, no experimental checkpoint is promoted, and no experiment initiates payments.

## Reproduction

Use Python 3.11 or later, uv, and the repository root. The measured local run used Python 3.14 on Apple silicon, three CPU threads, PyTorch 2.10, PyTorch Geometric 2.8.1 and XGBoost 3.5. On macOS the XGBoost wheel needs the OpenMP runtime. The graph library calls a legacy TorchScript API absent in the previously installed PyTorch 2.16. The project lock pins a compatible version. Isolated PostgreSQL server tools, curl and the test assets are needed for the full suite. Initial setup fetches dependencies and weights. Inference and training use local artifacts.

```sh
uv sync --locked
.venv/bin/python -m evaluation.services
.venv/bin/python -m unittest tests.test_research
.venv/bin/python -m evaluation.research
.venv/bin/python -m evaluation.check
.venv/bin/python -m evaluation.check --full
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

The full command includes a fresh study and checks the resulting files. The standalone research command is useful when iterating without database integrations. For browser verification, install Chrome and Node 24, then run the following.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
npm --prefix frontend test
```

[The offline review form](../review/phase7/index.html) is ready to use. Rebuild its embedded packets with `.venv/bin/python -m evaluation.review_form`. See the [instructions](../review/phase7/README.md) for independent assessment, reviewer disagreements and versioned imports.

## Population, isolation and validity

The [population builder](../simulator/population.py) generated a separate research dataset with seed 7742. A pilot used 7741 for environment and model smoke tests. The primary run contains 50,000 transactions, 5,000 customers, 500 merchants, 2,000 disputes and 14,320 rendered documents. The snapshot filters excluded 2,223 later events. Only authorized, cutoff-visible records enter retrieval. Identity fields and generator fault labels are excluded from learned features. Approved overlap signals do not identify another case.

| Partition | Disputes | Use |
|---|---:|---|
| Train | 1,200 | Fit imputation, scaling, queue models and encoder subsets |
| Validation | 300 | Select settings and thresholds |
| Calibration | 200 | Calibrate queue probabilities |
| Synthetic test | 200 | Score the frozen comparisons |
| Blind reserve | 100 | Independent human assessment only |

The chronological cohorts are customer-, merchant-, invoice- and transaction-disjoint. Within the last cohort, the blind sample keeps customer and invoice families intact. It can share merchants with the 200 synthetic test cases. All test merchants are unseen in training. Cold-start results therefore describe the entire test cohort and cannot estimate the penalty versus a familiar merchant. Controls with different wording assess template reuse. Primary template language recurs across periods.

The offline queue target is a **synthetic proxy** for material conflict. A wrong delivery zone, permitted invoice overlap or conflicting shipment statement is positive. Clean records and duplicate notices are routine. Missing proof, delayed scans and incomplete histories are indeterminate. Out of 200 tests, 63 are positive, 43 routine and 94 indeterminate. The queue models use the 106 determinate cases. The investigation comparison includes all 200. No model sees the hidden reason code, test answers or human reserve as training examples. Unsupported dispute categories route to a person.

## Retrieval experiment

[Investigation harness](../evaluation/research/arms.py) · [Metrics](../evaluation/research/metrics.py) · [Measured results](../examples/phase7/results.json)

Each trial asks a single question about whether the file supports a conflict, a routine assessment or abstention. This constrained task limits the conclusions that can be drawn about longer reports. R uses deterministic SQL over authorized records, the reference ledger and policy. A sees only the starting complaint and payment context. B ranks MiniLM vectors by exact cosine similarity. C fuses keyword and vector ranks. D expands scoped shipment and invoice graph paths. E adds event time and parent relationships. F checks E's proposal with a separate speaker and text check. The final verifier requires supporting source references, matching versions and agreement with the complete visible packet.

A–F use a local SmolLM2 135M Instruct model with decoding restricted to three choices, temperature 0.7, seeds 17, 42 and 91, at most 256 tokens per attempt, one model pass and zero retries. The critic is deterministic. No provider charges were incurred. Equivalent normalized prompts share computed logits. The seeds draw independently from the same distribution, so repeated attempts are correlated. A seed is never counted as a separate case for uncertainty estimates.

| Arm | Evidence recall | Counterevidence recall | Coverage | Tuned recall | Tuned coverage |
|---|---:|---:|---:|---:|---:|
| R · deterministic | 100.0% | 100.0% | 53.0% | 100.0% | 53.0% |
| A · initial packet | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| B · vector | 88.2% | 89.0% | 11.2% | 97.6% | 13.5% |
| C · hybrid | 88.0% | 84.1% | 11.2% | 98.1% | 17.0% |
| D · graph | 88.0% | 84.1% | 11.2% | 98.1% | 17.0% |
| E · temporal graph | 88.0% | 98.3% | 17.2% | 98.1% | 22.7% |
| F · temporal graph with critic | 88.0% | 98.3% | 17.2% | 98.1% | 22.7% |

The equal-budget study allows B–F four extra sources. R and A are access references. The tuned study evaluates three, four and five additional records on 36 validation cases and chooses maximum recall, favoring a smaller context on ties. All retrieval arms selected five. The tuned difference includes evidence volume. Reported counterevidence recall uses the visible merchant statement, carrier scan, receipt and overlap groups as potential challenges to the complaint. This proxy can include a statement supporting the complaint.

For E versus C, 1,000 paired bootstrap resamples over 171 customer families yielded a counterevidence gain of 14.17 percentage points with a 95% interval of 11.89 to 16.62. Coverage gained 6.00 points with an interval of 3.18 to 9.57. Overall recall was unchanged. The predeclared decision requires a lower confidence bound above two points of overall recall, at most two points of lost coverage, at most 25% extra cost and no increase in unsupported claims. The evidence does not support promotion.

The equal-budget E arm disagreed across seeds on 148 of 200 raw decisions. Before the final gate, 77.1% of its proposed assertions lacked support under the file rules. F suppressed these before final verification and added no coverage. Zero unsupported assertions survived the shared gate in this run. The resulting selective accuracy is conditioned on a strict verifier using related rules and synthetic labels. A had zero coverage and undefined selective accuracy. This benchmark cannot establish real-world accuracy.

### Paired diagnostics

- Disconnecting shipment links reduced path recall to 64.0%. Coverage rose to 20.8% even as counterevidence recall fell to 86.6%. The change shows why coverage alone can mislead.
- Removing the scan from extracted facts reduced coverage from 17.2% to 6.0%. Suppressing the contradiction detector yielded zero coverage in this configuration. Neither intervention bypassed the final gate.
- A deterministic source-priority control reached 96.2% recall. The extra reranker improved MRR from 0.925 to 0.965 without changing overall recall. These synthetic probes leave the human-verified entity, evidence and extraction comparisons pending.
- Calibration bins, exact claim-pair counts, raw and gated failures, instability, evidence volume, tokens, latency percentiles and support denominators are in the JSON results. Timings allocate a batch's model time across unique prompts and reuse this estimate on cache hits. They exclude offline index preparation and do not represent live request latency. Phase 6 measured the separate serving path.

## Evidence classification

The [text experiment](../evaluation/research/text.py) covers payment, refund, delivery, complaint, merchant response and other. Mixed documents can receive multiple labels. Zero-shot compares embeddings with descriptions. Four-shot averages four training examples per label. Fine-tuning updates the last MiniLM encoder block and a six-output classification head for three epochs over 812 training items. Validation selects the multilabel threshold. Three independently initialized fine-tuning runs contribute to the reported ensemble.

| Method | Generated test macro-F1 | Separate wording controls macro-F1 |
|---|---:|---:|
| Zero-shot | 0.659 | 0.583 |
| Four-shot | 0.900 | 0.515 |
| Fine-tuned MiniLM | 1.000 | 0.776 |

The primary test includes 1,623 items from 200 cases. A separate set of 15 authored examples uses unfamiliar language and mixed categories. It is a small diagnostic set written separately from the renderer. No independent human validation has occurred. The 0.224 fine-tuning gap is a warning about template dependence. Additional prose from independent authors is needed before deploying a classifier.

## Queue prioritization

The [ranking experiment](../evaluation/research/queue.py) compares three tabular baselines with three PyTorch Geometric models. Inputs include purchase amount, refund fraction, available prior purchase history, complaint age and source count. Missing numeric features use training means and binary missingness indicators. Each directed graph message comes from an earlier purchase associated with the same buyer or merchant. The heterogeneous variant uses separate relation weights. Source nodes supply messages and only case nodes receive updates. The normal limit is eight neighbors per relation. Comparing with unbounded traversal found 93 merchant histories above the cap.

Validation selects a classification threshold before a separate period fits logistic calibration. AP is average precision, the stepwise area under the precision–recall curve. Brier measures squared probability error, so smaller is better. Queue recall uses 21 positions for 106 eligible cases. Delay is a simulation in batches at that capacity.

| Method | AP | ROC-AUC | Macro-F1 | Brier | Recall at 21 | Mean delay for positives |
|---|---:|---:|---:|---:|---:|---:|
| Oldest first | — | — | — | — | 15.9% | 2.11 |
| Logistic regression | 0.618 | 0.511 | 0.448 | 0.241 | 23.8% | 1.98 |
| Random forest | 0.712 | 0.715 | 0.676 | 0.224 | 20.6% | 1.60 |
| XGBoost | 0.692 | 0.647 | 0.627 | 0.227 | 22.2% | 1.73 |
| GraphSAGE | 0.713 | 0.701 | 0.605 | 0.225 | 20.6% | 1.67 |
| GAT | 0.708 | 0.680 | 0.565 | 0.236 | 25.4% | 1.67 |
| Heterogeneous GraphSAGE | 0.712 | 0.698 | 0.573 | 0.228 | 22.2% | 1.62 |

GraphSAGE's AP difference from random forest was +0.001. The paired 95% interval across 97 families was −0.061 to +0.055. A claim of graph superiority would be unsupported. Keep the age-based fallback. Random forest is a reasonable offline comparator for a future independent review. A known simulator shortcut is that duplicate notices always use a quarter refund. A predictor can learn this association without understanding a dispute. The tests verify invariance to names, reputation and sequential IDs, which is a narrow check of the feature allowlist. This cannot establish fairness for real customer groups.

The Brier deterioration alert triggers above 0.05 between earlier and later test halves. No trained model crossed that threshold here. An injected shift exercises the alert path. The per-model results include cold merchants, missing buyer history, returning buyers, calibration bins, high-confidence mistakes and seed variation. Missing denominators remain unavailable. The small cohort, programmed priors and shared templates limit interpretation.

## Audit trail and limits

The [20 named audit tests](../tests/test_research.py) exercise rare classes, leakage, data correction, missing inputs, uncertainty, calibration, novelty and safe routing. [Research integration checks](../evaluation/research_checks.py) run the study and verify provenance, disjointness, model outputs, source-backed publication and blind-set exclusion. The full checker also repeats the earlier functional, database and model integrations.

Each execution creates a timestamped directory under `reports/research/`. The manifest records exact inputs, source and lock digests, model weights, prompts, seeds, budgets and output hashes. A failed run retains its failure class and partial files. A successful run updates `latest.json`. Private draft traces include the selected records, pre-verification and final decisions, versions and a hashed case key. They remain in the local evaluation directory. The [result snapshot](../examples/phase7/results.json) and [catalogue manifest](../examples/phase7/suite.json) can be inspected without training. The project uses a source digest because this workspace has no Git commit.

The primary comparisons use a fixed synthetic test set. Repeated checks of the same data are regression runs. The timing and intervals describe this local workload. No real dispute data, user outcomes, production delay measurements or human-verified accuracy claims are included. The independent evaluation and any operational adoption require separate evidence.

## Measured portfolio statements

- Built a reproducible synthetic dispute benchmark over 50,000 transactions and 2,000 disputes with chronological splits, entity-disjoint audits and 100 reserved review packets.
- Compared seven investigation strategies with source verification. Temporal ranking increased counterevidence recall by 14.17 percentage points versus hybrid retrieval at four results while overall evidence recall stayed unchanged.
- Evaluated six queue models and three text classifiers. Reported an inconclusive GraphSAGE advantage and a 0.224 macro-F1 drop on unfamiliar wording, and kept learned models offline.
