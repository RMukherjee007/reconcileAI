# Phase 3 · Evidence, matching and graph retrieval

[Plan](../README.md) · [Document cases](SCENARIOS.md#doc) · [Entity cases](SCENARIOS.md#ent) · [Ledger](PHASE2.md)

This page records the Phase 3 baseline. See [Phase 4](PHASE4.md) for cumulative checks, report paths and retrieval measurements.

## Reproduce the receipt correction

Run `python3 -m simulator.evidence` from the workspace root. The [example](../simulator/evidence.py) keeps the MIX-02 ledger fixed while advancing the document watermark. Two submissions share one file. It claims a ₹100,000 refund against a ₹10,000 posting. The discrepancy includes the source, version, checksum, page and character offsets. A second version corrects the amount, the duplicate is withdrawn and the discrepancy clears. Unrefunded principal stays at ₹35,000. The graph traces the payment, refunds, reversal and open chargeback. This example uses local synthetic inputs and makes no external calls.

## Run verification

Install uv, curl and PostgreSQL server utilities including `pg_config`, `initdb` and `pg_ctl`. Use a non-root account. The verified local environment used Python 3.14. The initial setup needs network access for dependencies and assets.

```sh
uv sync --locked
.venv/bin/python -m evaluation.services
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m evaluation.check
.venv/bin/python -m evaluation.check --full
```

[Setup](../evaluation/services.py) verifies [SHA-256 checksums](../evaluation/assets.json) and keeps Tesseract English data, MiniLM and Neo4j Community 5.26.5 under the ignored `.local-services/` directory. Re-run setup to check cached files. The integration suite starts temporary password-protected PostgreSQL and loopback Neo4j instances, uses the locked Java 21 runtime, runs the model locally on CPU and creates an in-memory Qdrant collection. It does not require a running database, remote model or paid account.

| Local result | What was checked |
|---|---|
| 162 fast tests | `reports/unit.json` includes all 50 named WP3 tests and six traversal fixtures. |
| 173 cumulative tests | `reports/phase3.json` includes the population audit, PostgreSQL tests and the real projection round trip. |
| 25 DOC and 25 ENT | [Document tests](../tests/test_documents.py) and [entity tests](../tests/test_entities.py) cover eight demo and 42 full-only scenarios. Each has a `phase3_check` entry. |
| 61 ledger checks | All 35 FIN, 25 TIM and MIX-02 remain green. |
| 14,303 rendered documents | 14,080 eligible, 223 outside the permitted snapshot. All 39,567 returned claim spans resolved to source versions. The audit checks each visible invoice number, posting identifier and amount against its parent observation. |
| 2,000 cases and 50,000 transactions | The prior population, split and financial lifecycle checks run alongside evidence extraction. The large population audit uses rendered text. Real OCR, graph and model tests use smaller controlled fixtures. |

The report records runtime, dependency, asset and migration digests. The [CI workflow](../.github/workflows/phase1.yml) is configured to upload it. Verification here was local. Each scenario's integrated product `acceptance` field remains open.

## Evidence and access contracts

- [Documents](../backend/documents.py) accept UTF-8 text, PDF, PNG and JPEG. Limits are 8 MB, 32 pages, 12 million pixels per raster and 500,000 extracted characters. PDF extraction prefers selectable text and falls back to OCR for image-only pages. Unicode offsets are zero-based, end-exclusive within a one-based extracted page. Raw snippets stay attached to normalized amounts, identifiers, dates and UTC instants.
- [Evidence](../backend/evidence.py) retains submissions separately from independent content. Compare reviewed source revisions with `changes`, recheck citations with `verify` and use `invalidated` to identify dependencies requiring review. A failed citation goes into the packet's re-extraction set. Rebuilds regenerate claims from canonical bytes. Only unambiguous booked ledger entries support amount comparisons.
- [Migration 003](../migrations/003_evidence.sql) stores content once by checksum and appends versions, withdrawal records and approved links. The ingest role calls `submit` with separately attested identifiers and relationships. It obtains the committed evidence sequence. PostgreSQL assigns that sequence across cases so new aggregate evidence cannot appear in an older snapshot. Ledger sequences remain per case. Pin the cutoff, document watermark and ledger run together. The two sequence numbers belong to separate streams.
- [Review](../backend/evidence_store.py) takes a scoped database connection, case, cutoff, evidence mark, index, projection and optional pinned ledger run. Use a private projection scope and fresh committed reads. Call `rebuild()`, then `search(query, exact=True)`, `search(query)` or `walk(start, template)`. Each query reloads the authorized snapshot. Live restrictions and withdrawals override historical access. Current grant changes, corrections and altered graph data invalidate stale projections. A permitted overlap contains a local citation and a signal. Foreign identifiers, documents and counts stay inside the aggregate.
- [Matching](../backend/entities.py) uses approved profiles, validity windows and explicit verification. Contact details, devices, instruments and names only give candidate reasons. Compromised accounts and tied strong matches remain unresolved. Trusted invoice scope includes issuer and series. In the synthetic population the transaction merchant and invoice calendar year supply those fields. Tracking scope includes carrier and shipment interval.
- [Projections](../backend/projections.py) rebuild a case graph transactionally and compare its manifest, nodes, endpoints and edge provenance to the canonical graph before traversal. The local exact cosine baseline and embedded Qdrant use the same normalized 384-dimensional MiniLM vectors. Only resolvable, non-uncertain claims are indexed. The [integration test](../evaluation/phase3_checks.py) checks ordering and scores, injects a stale payload and a changed relationship, then exercises reindexing, permissions, correction and withdrawal.

## Traversal comparison

The [six fixed fixtures](../evaluation/paths.py) have one permitted target and one foreign decoy each. Both strategies use the same relation rules. The baseline caps depth at two. The template strategy reached six targets and the baseline reached two. This comparison measures only the six fixture paths.

| Template | Maximum hops | Two-hop target | Template target |
|---|---:|---|---|
| Payment | 2 | Found | Found |
| Refund | 3 | Missed | Found |
| Invoice | 3 | Found | Found |
| Shipment | 4 | Missed | Found |
| Replacement | 5 | Missed | Found |
| Cross-case aggregate | 5 | Missed | Found |

Traversal checks relation order, verification, timestamps and case scope. It caps expansion at 50 eligible neighbors per node, 250 unique nodes and one second. Results include provenance, cycle and truncation indicators. Timing in `paths` measures in-memory expansion after authorization and graph construction. A truncated result cannot establish absence.

## Limits and handoff

This phase is for synthetic evidence. Extraction uses the supported receipt and message formats. English OCR results require verification. Mixed-language examples use a supplied translation. Handwriting and suspected edits are explicit review signals. The blur check is a heuristic. The tenfold OCR error is deliberately injected alongside an independent native OCR test. No general handwriting recognition, document forensics or translation model is claimed.

The adapters are for trusted local workers. Use the scoped database wrapper for reviewer queries. Standalone in-memory fixtures assume authorized inputs. Rebuilds are explicit and operate on one case at a time. Phase 4 adds policy applicability, hybrid ranking, counterevidence retrieval and semantic contradiction checks. The later workflow and reviewer interface own final publication and human decisions.
