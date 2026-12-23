# Phase 2 · Financial ledger and historical replay

[Plan](../README.md) · [Financial cases](SCENARIOS.md#fin) · [Temporal cases](SCENARIOS.md#tim) · [Phase 1](PHASE1.md)

This is the original Phase 2 baseline. The [Phase 3 guide](PHASE3.md) supersedes the setup, test counts and report path below.

## Reproduce the exit case

From the project root, run the simulator or read the same [example export](../examples/mix-02.jsonl) from disk.

```sh
python3 -m simulator MIX-02
python3 -m backend.replay examples/mix-02.jsonl --case C-phone-02 --cutoff 2026-01-08T00:00:00Z --mark 8 --line phone
```

Omit `--line phone` to see the whole authorized case, sources, attempts, revisions and timeline. Amounts in the JSON are integer minor units. The standalone CLI operates on trusted local synthetic exports. Anyone with access to the file can read it. Database reads enforce the session's scope.

| Component | Amount | Treatment |
|---|---:|---|
| Captured payment | ₹45,000 | Principal |
| Settled refunds | ₹10,000 and ₹5,000 | Two separate credits |
| Reversal against the second refund | ₹5,000 | Restores that principal once |
| Unrefunded principal | **₹35,000** | ₹45,000 less ₹10,000 net refunds |
| Pending refund | ₹15,000 | Shown separately |
| Open chargeback | ₹20,000 | Shown separately and flagged for overlap |

The overlap escalates to review. The unrefunded balance does not establish entitlement to a new payment. No funds move.

## How the ledger works

1. [Canonical events](../backend/events.py) distinguish a scoped notification reference from a normalized economic key. Each case is one authorized investigation scope. A key identifies one economic object within that scope. Several processors can report the same object. Different objects need distinct keys. Keep separate disputes linked to their own lines. Exact duplicate receipts preserve attempts. A changed payload under the same reference triggers a collision. A legitimate change uses a new reference.
2. [Historical selection](../backend/history.py) applies case access, the recording cutoff and committed sequence before choosing active revisions. The cutoff is inclusive. A correction supplies a replacement payload and links the previous reference within the same source and account. A withdrawal removes that version from the active view. A reversal is a distinct posting. Unknown recording times are represented by an intake timestamp and `trusted_recording=false`. The report counts the gap and excludes the evidence.
3. Source timestamps retain their original text. Offset-aware times normalize to UTC. Naive times require an IANA zone. Ambiguous and nonexistent local times require clarification. Day and minute precision use half-open intervals. The comparison API returns before, after, tie or uncertain. Display order alone cannot establish causality. Scheduled activity is kept separate. Use `--zone` to choose the calendar for grouping.
4. [Ledger reduction](../backend/ledger.py) resolves economic states and explicitly linked parents before computing each currency, payment leg and order line. It separates an attested opening capture from a capture notice with one or more settlement portions. The phase 1 [transition table](../backend/lifecycle.py) governs status progression. A missing or inconsistent parent, ambiguous allocation, invalid conversion, excess posting or incomplete history can withhold definitive totals. Examine issues, unmatched amounts and references alongside the balance.
5. The synthetic fixture contract uses a case-wide trusted `coverage` event marked `complete` at the exact cutoff. This attestation covers every leg in that export. Selecting an arbitrary earlier time with no matching marker deliberately withholds a definitive balance. Do not infer missing exchange rates. The tested currency scales cover INR, USD, EUR, GBP, JPY, KRW and KWD. Conversion records use decimal strings, a source, an effective timestamp and half-up or half-even rounding. A rounding mismatch across allocations requires clarification.
6. Subscription mandates, renewals, cancellations, shipments, replacements and returns are attributed context. A return does not create a refund. An unpaid replacement adds no principal. The ledger tracks closure and reopening as linked dispute revisions. Policy changes and permitted relationship signals use the same historical filter. Full policy interpretation, graph traversal and human review are later work.

## Database operations

The disposable test harness applies [migration 001](../migrations/001_foundation.sql) and [migration 002](../migrations/002_ledger.sql). Use a dedicated synthetic cluster. The first migration creates cluster-wide roles. The test harness never migrates an existing project database.

The [PostgreSQL adapter](../backend/ledger_store.py) exposes four operations.

| Operation | Contract |
|---|---|
| `append` | Ingestion role. A per-case counter serializes writes. Commit receipts, accepted events, allocations, dispute lines, revision links and projection jobs together. Keep rejected and conflicting attempts for diagnostics. |
| `project` | Ingestion worker. Claim a bounded batch, project event references to the local timeline index and mark those jobs applied atomically. A rollback leaves the jobs available. Neo4j and vector workers follow in WP3. |
| `pin` | Authorized session. Save an immutable cutoff, permitted sequence ceiling, overlap permission and calendar zone under a run ID. Reuse the same ID for the same snapshot. |
| `read_ledger` | Read-only session. Recheck current permissions and restrictions before replaying the pinned inputs. It returns the ledger packet including line totals and unresolved amounts. |

The snapshot freezes data selection. A historical run recomputed after a rule change can have different results. Use the matching runtime fingerprint from the verification report for reproducibility. Production authentication, live financial feeds, and automated decisions remain outside the local prototype.

## Verification

```sh
python3 -m evaluation.check
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m evaluation.check --full
```

For a fresh environment use `uv sync --locked` and install PostgreSQL server tools first. The local full run passed 113 tests, including 10 PostgreSQL integration tests. The full command writes `reports/phase2.json`. The fast command writes `reports/unit.json`. The [CI workflow](../.github/workflows/phase1.yml) runs the full command and uploads the Phase 2 report. No remote workflow execution was performed.

- [Financial tests](../tests/test_finance.py) exercise FIN-01 through FIN-35, MIX-02, 200 randomized conservation and duplication trials, exchange-rate rounding, item caps and the replay export.
- [Temporal tests](../tests/test_timing.py) exercise TIM-01 through TIM-25, including 100 shuffled replays, DST transitions, corrections, withdrawal and late evidence. A Jan 5 delivery first recorded Jan 10 is absent on Jan 8.
- [Database checks](../evaluation/pg_checks.py) exercise atomic rollback, job replay, permission isolation, pinned corrections, duplicate receipts and database-backed reconciliation for all 2,000 synthetic disputes. Their unrefunded balances, including withheld results, matched the offline expectations. The separate population audit checks 50,000 transaction histories.
- Each of the 60 WP2 scenarios plus MIX-02 has a named ledger test and a `phase2_check` result. The separate `acceptance` field tracks the eventual integrated product. A passing ledger test alone does not certify the API, document extraction, graph or user interface.
