# Phase 1 verification and local operations

[Implementation plan](../README.md) · [Architecture](ARCHITECTURE.md) · [Research protocol](VALIDATION.md)

This page records the original Phase 1 baseline. The [Phase 2 guide](PHASE2.md) supersedes the report path, current test counts and next steps.

## Scope delivered

| WP1 exit condition | Implementation and evidence |
|---|---|
| Repeatable generation | [Seeded world and renderer](../simulator/population.py), versioned manifest, independent regeneration check and [overwrite protection test](../tests/test_population.py) |
| Clean, ambiguous and revised cases | [Three hand-authored reference checks](../tests/test_reference.py) with expected balances, evidence requests, source links and dispositions |
| Financial and policy rules | [Seven object lifecycles](../backend/lifecycle.py), [source authority](../backend/domain.py), [V1 requirement table](../backend/requirements.py) and [transition tests](../tests/test_lifecycle.py) |
| No future-only evidence changes earlier input | [Cutoff and watermark tests](../tests/test_contracts.py) plus [whole-population replay comparison](../evaluation/population.py) |
| Database role isolation | [Migration](../migrations/001_foundation.sql), [ingestion and read adapter](../backend/storage.py) and [real PostgreSQL tests](../evaluation/pg_checks.py) |
| Reproducibility and automation | [Dependency lock](../uv.lock), [CI workflow](../.github/workflows/phase1.yml), [catalogue checker](../evaluation/check.py) and versioned reports |

## Run locally

Run at the project root. The fast command uses Python 3.11+ and the standard library. The full suite needs uv, PostgreSQL server utilities available through pg_config and permission to start a private Unix-socket cluster as a non-root user. The first dependency installation requires access to the package index.

```sh
python3 -m evaluation.check
uv sync --locked
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m evaluation.check --full
```

The full command generates the default population or regenerates it independently and compares file hashes against the existing output. It then checks splits, transaction lineage, document links, full causal histories and historical views. Finally it runs unit and PostgreSQL integration tests. The fixture audits occur outside the unittest count. A failure exits nonzero. Check the run timestamp before using an existing report after an interrupted run.

A separate seed needs a fresh destination. Existing mismatched outputs are never intentionally replaced.

```sh
python3 -m simulator.population --seed 99 --output data/generated/seed-99
```

### Outputs

| Local output | Role and contents |
|---|---|
| `data/generated/population-v1/manifest.json` | Dataset and schema versions, generator fingerprint, seed, scale, populations, split configuration, file hashes and lineage |
| `transactions.jsonl` | Synthetic purchases with opaque customer, merchant, payment and optional dispute identifiers |
| `answers.jsonl` | **Offline evaluator only.** World outcome, fault, split, expected amount and disposition. Never mount this folder into a deployed runtime. |
| `observations.jsonl` | Observable events with occurrence, recording and sequence fields. Serve only through a filtered snapshot. |
| `documents.jsonl` | Synthetic text for invoices, amounts, customer messages, merchant statements and shipping evidence. Each row is tied to the source observation. |
| `reports/unit.json` and `reports/phase1.json` | Per-test outcomes, fingerprints and all 300 catalogue IDs with their fixture, expected assertion, linked checks and open acceptance status. The full report also includes population summaries. |

These local artifacts are ignored by version control. The CI job uploads only the full verification report. No credentials, raw answer files or customer records are required in the repository.

## Verified baseline

On macOS with Python 3.14.5 in the virtual environment and PostgreSQL 15.18, 30 local checks and 5 database checks passed. Ruff lint and formatting passed. The workflow is configured for GitHub Actions. The workspace has no remote CI run.

Seed 42 generated 50,000 transactions, 5,000 customers, 500 merchants, 2,000 disputes, 18,525 observations and 14,303 synthetic text documents. The default generator uses nonoverlapping date windows and distinct customer and merchant pools. Train, validation, calibration and test contain 1,200, 300, 200 and 300 disputes respectively. The schedule covers a normal control, delayed scan, wrong location, missing recipient proof, invoice overlap, duplicate notification, missing scan, partial ledger coverage and a contradictory merchant statement.

The fixture audit checked 50,000 valid authorization and capture histories, including associated refunds. It compared all 2,000 investigation packets to independently specified synthetic amounts and dispositions, then compared each packet to the result with future rows physically removed. It observed 445 ready for review, 1,111 requests for evidence and 444 escalations. These counts describe programmed synthetic conditions. They are neither estimates of operational rates nor model-quality measurements. The split called test has been exercised for data-contract validation. A separate frozen, manually reviewed blind evaluation is planned in WP7.

## Database boundary

The test harness creates a dedicated cluster in a private temporary directory with random login passwords, Unix sockets and no TCP listener. It applies the migration, checks repeat application, bulk-loads the population, checks allowed and denied reads and verifies atomic rollback. Teardown stops and removes that cluster. The data files remain. The migration creates cluster-wide group roles and is intended for a dedicated database cluster only. Never target an existing shared instance.

- The ingestion login can insert operational records. It cannot query the operational tables or answer key.
- The evaluator can read and insert scoring labels. It cannot read investigation observations.
- Runtime and reviewer logins can use only approved read functions for cases granted to their own session identity. The caller can narrow the cutoff and watermark. Missing grants, revoked grants and restricted cases deny access. Sensitive merchant and complaint text and invoice identifiers are withheld from the reference report.
- The owner provisions access. During evidence removal a restriction suspends the entire case, including its documents. Physical deletion propagation to derived stores and production authentication are later work.

PostgreSQL enforces the database boundary. The local developer running the offline generator owns the files and can read them. The runtime package has no offline imports. This harness does not isolate arbitrary processes running as the same operating-system user.

## Where Phase 2 begins

The lifecycle validator handles ordered transitions, typed parents, duplicate events, partial settlements and credit bounds. The investigation packet still consumes a simplified, pre-attributed opening ledger for one order and one currency. It requires explicit coverage markers and never reconstructs unseen payment states. Phase 2 connects live event histories to a revision-aware ledger, including allocations, corrected postings, outbox processing and general historical replay. The current document writer produces templates and approved synthetic overlap signals. OCR, independent entity matching, semantic contradiction detection, graph retrieval, agents and the reviewer application remain later milestones.
