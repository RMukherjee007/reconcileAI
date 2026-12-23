# Phase 4 · Policy, retrieval and contradictions

[Plan](../README.md) · [20 policy cases](SCENARIOS.md#pol) · [30 contradiction cases](SCENARIOS.md#con) · [Evidence storage](PHASE3.md)

This page records the Phase 4 baseline. See [Phase 5](PHASE5.md) for the current workflow, test counts and report paths.

## Run the example

Run `python3 -m simulator.phase4` from the project root. The [synthetic example](../simulator/phase4.py) holds the MIX-02 ledger fixed. A receipt claims ₹20,000 against a ₹10,000 settled refund. The first comparison cites both amounts and requests reconciliation. A corrected receipt clears that conflict. The ₹35,000 unrefunded principal stays unchanged. The separate pending refund and open chargeback still require ledger review.

## Verify locally

Use uv, curl and PostgreSQL server utilities with a non-root account. The [setup guide](PHASE3.md#run-verification) describes the local model, checksummed assets and temporary databases. The commands below require network access only for the initial dependencies and assets.

```sh
uv sync --locked
.venv/bin/python -m evaluation.services
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m evaluation.check
.venv/bin/python -m evaluation.check --full
```

The fast suite passed 226 tests and writes `reports/unit.json`. The full suite passed 237 tests and writes `reports/phase4.json`. It includes all 61 earlier ledger checks, 50 earlier evidence checks and **50 named Phase 4 checks** across 11 demo and 39 full-only cases. See the [policy fixtures](../tests/test_policy.py), [contradiction fixtures](../tests/test_contradictions.py) and [cross-component controls](../tests/test_phase4.py). Each POL and CON entry carries a `phase4_check`, linked test name and test outcome. The separate integrated product acceptance field stays open. The [workflow](../.github/workflows/phase1.yml) targets this report. Only local execution was verified.

## How to use the implementation

- [Policy](../backend/policy.py) contains a trusted synthetic library. Pass an item per disputed order line to `resolve`. The decision records trigger times, region evidence, effective versions, excluded fields, applicable text, priority, referenced exclusions, proof dependencies, deadlines and a version digest. Uploaded artifacts never enter the library. Clauses recorded after the cutoff are invisible. Version starts are inclusive and ends exclusive. Calendar deadlines preserve local wall time. Ambiguous or nonexistent local times require review.
- [Retrieval](../backend/retrieval.py) takes a scoped packet, matching graph and optional Phase 3 vector index. `Search.run` accepts a query, mode and top K. The SQL reference builds a transient in-memory SQLite table from verified spans. PostgreSQL remains authoritative. The other paths support BM25, local MiniLM with embedded Qdrant, reciprocal rank fusion, graph-only search, graph-assisted fusion, temporal ranking and deterministic reranking by subject, predicate and path. Presentation groups duplicate file content. Traces include scores, model and graph versions, source anchors, query digest, cutoff, graph path, missing sources, truncation and latency.
- [Normalization](../backend/comparison_inputs.py) combines attributed source spans, the pinned ledger and permitted reuse signals. [Comparisons](../backend/contradictions.py) operate on matching case, subject, order, line, leg, quantity, unit and role. Explicit rules handle polarity, lifecycle changes, missing proof, uncertain extraction, occurrence versus upload time, identity, redirects, nearby locations, conversions, fees, provenance and corrections. A confirmed contradiction establishes incompatible claims. It makes no determination of intent.
- [Assembly](../backend/phase4.py) exposes `review_case` for a Phase 3 database review, `assess` for trusted snapshot inputs and `assess_observations` for the original one-parcel synthetic feed. Database reads recheck access and graph content. Use a fresh authorized packet and reviewed mappings for every run. Policy items, proof references, bindings and structured supplemental statements are trusted inputs supplied by the calling worker. The calling worker must scope those to the same case and cutoff. The database wrapper checks stored records and projections. It does not independently authenticate externally supplied mappings.
- Findings distinguish **confirmed contradiction**, **potential contradiction**, **explained discrepancy**, **insufficient evidence** and **data quality issue**. Each finding identifies its predicate, source set, aligned scope and times. The engine searches the full aligned evidence group for alternative explanations independently of display K. It retains both sides, consulted references, explanation excerpts and requests. Stable finding IDs deduplicate repeated discoveries. Passing a previous compatible comparison produces revision links for changed assessments. The caller retains prior reports.
- The [integration test](../evaluation/phase3_checks.py) runs the assembled path with a scoped PostgreSQL ledger and artifacts, Neo4j, MiniLM and Qdrant. It checks invoice overlap, money disagreement, policy eligibility, stale vectors and access revocation. Human review and withholding are the only dispositions. No funds move.

## Frozen retrieval measurements

The [input](../examples/retrieval-v1.json) has four tasks covering payment, refund, shipment and invoice evidence. It includes a duplicate, a correction, a future submission and distractors. Each task has a direct query and a [plain-language variant](../examples/retrieval-paraphrases-v1.json). The [independent labels](../evaluation/relevance-v1.json) identify two relevant sources per task including one contrary source. Tests pin all three file hashes. The [scorer](../evaluation/retrieval.py) records individual hits and macro averages at K = 2.

| Mode | Recall@2 | Contrary source recall@2 | MRR | NDCG@2 |
|---|---:|---:|---:|---:|
| SQL rules | 100% | 100% | 1.000 | 1.000 |
| BM25 | 50% | 50% | 0.500 | 0.500 |
| Vector | 56.25% | 62.5% | 0.625 | 0.577 |
| BM25 and vector fusion | 56.25% | 62.5% | 0.625 | 0.577 |
| Graph only | 100% | 100% | 1.000 | 1.000 |
| Fusion with graph | 100% | 100% | 1.000 | 1.000 |
| Temporal ranking | 100% | 100% | 1.000 | 1.000 |
| Reranked | 100% | 100% | 1.000 | 1.000 |

These eight queries share four evidence groups. The SQL path has a structured subject and kind filter. Graph paths use supplied verified links. Plain-language variants omit identifiers from the text while retaining structured query fields. The results characterize this small fixture and cannot establish a general advantage or isolate the benefit of reranking. The larger controlled study remains in [validation](VALIDATION.md).

## Population and limits

The cumulative audit rechecked 50,000 transaction histories, 2,000 disputes and 39,567 permitted spans. Phase 4 found 1,483 instances of insufficient evidence and 444 potential contradictions in the original synthetic feed. Counts describe findings and may overlap within a case.

**All 2,000 original policy decisions stayed unresolved** because the source feed lacks evidence about the gift exception. No negative answer was inferred. The evaluator separately reran each case with explicit affirmative and negative gift evidence. All 2,000 affirmative controls selected the authorized-recipient exception. Of the 2,000 negative controls, 1,707 selected the original recipient rule and 293 selected the July signed-receipt version. These controlled interventions leave the original evidence and scores unchanged.

The library is fictional. Free-text comparisons use a bounded vocabulary of attributed claims, polarity and supported lifecycle states. Coordinates, rates, authorizations and similar facts require structured evidence. The reranker uses explicit features. This phase does not train a model, provide open-domain language inference or publish a recommendation. Phase 5 adds bounded orchestration and independent verification.
