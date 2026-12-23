# Phase 8 · Hardening and regression coverage

[Plan](../README.md) · [Original audit](../audit/PHASES_1_TO_7.md) · [Before](../audit/observations.json) · [After](../audit/phase8.json) · [Regression tests](../tests/test_phase8.py) · [Verification summary](../audit/verification.json)

The local synthetic reviewer remains a decision-support demo. Review actions update case history. They do not initiate financial transactions. The experimental models stay offline, and the human review sample remains reserved.

## What changed

The numbers refer to the twelve findings in the original audit. The new cross-phase tests run alongside the existing 300 catalogue entries.

| Package | Findings | Implementation and expected behavior |
| --- | --- | --- |
| 8.1 Evidence recovery | 1, 9 | Allocate versions above the surviving tombstone. Validate a proposed update before committing. Migrate existing collisions, preserve erasure, and isolate failed recovery. Use the actual stream sequences for cutoffs. |
| 8.2 Financial checks | 2, 3, 4, 6 | Keep the opening capture and final void separate. Reject ambiguous or later settlements. Require authorized sources and matching account coverage. Compare cumulative exposure per capture and line. Replay pinned inputs at verification and show final credits, reversals, requests, fees and losses where present. |
| 8.3 Policy and review | 5, 7, 8 | Resolve obligations against eligible statements for the item and order. Verify the carrier, affirmative delivery, destination and applicable signature or gift proof. Project the same detector inputs into the findings panel. Retain review independence across changes to evidence, access and configuration. |
| 8.4 Access and replay | 7, 8, 9, 10 | Apply positive principal grants in the review store. Filter supplemental evidence at the cutoff. Preserve typed edges and remove duplicate refund observations from the timeline. Compare completed manifests, including effective retrieval, and include simulator code in the runtime digest. Keep PostgreSQL checkpoints in the database. |
| 8.5 Research | 11, 12 | Read persisted comparison outputs back in case order. Check their claims against held-out synthetic categories and permitted document references, source types, versions, times and supporting text. Compare normalized training and control templates. Repeat feature construction with changed metadata and compare six models on paired inputs. |

## Regression examples

- Submitting, withdrawing and resubmitting upload-1 returns three successful responses. The retained versions are 2 and 3. Both projections drain and the store reopens.
- On a ₹45,000 capture, two independent ₹40,000 final credits trigger escalation. The ₹80,000 total is visible separately. Unrefunded principal continues to use settled refunds and reversals.
- A ledger projection with both captured and unrefunded increased by ₹1 fails verification. Raw replay inputs stay outside the exported JSON. Replay uses the same ledger reducer, so lifecycle and allocation tests remain necessary to catch errors in the reducer itself.
- RA-4122 requests a signed receipt. Attempting acceptance returns HTTP 409. The positive control uses matching order, location and authorized carrier evidence.
- RA-4111 shows both provenance and reuse findings. RA-4141 displays typed replacement edges. A late delivery previously visible in the January 8 timeline is absent until recorded.
- Repeating an exhausted stage advance preserves the original assignment and version. A reviewer cannot accept their own referral. Restriction clears the assignee and leaves independent review required.
- The deliberately unsupported research row now gets zero citation precision and recall and a post-check unsupported rate of one. Missing denominators remain unavailable. The independent checks apply to the synthetic reference vocabulary. Broader language understanding and real-world performance still require external labels.

## Upgrade and recovery

1. Back up the existing synthetic store and checkpoint volume and stop the previous process. On an existing investigation schema, apply [migration 004](../migrations/004_posting_authority.sql) as the schema owner after migrations 001–003. New isolated test databases run them in order. The migration preserves the existing function permissions. Ingestion credentials remain trusted to identify their ledger or processor feed.
2. Start the review service using the [local setup](PHASE6.md). Store initialization updates legacy case records and rebuilds affected projections. Runtime changes supersede old complete reports. Treat unfinished work from older journal formats as requiring a fresh investigation. Keep old journal files subject to the same retention and deletion controls as the store.
3. In PostgreSQL mode the service owns review_cases and review_checkpoints. SQLite remains available for the single-process demo. External projection calls run outside the case write transaction, serialize by case within the worker and recheck version and removal before publishing. Non-fallback tasks that fail three times enter quarantine. Repair the dependency and call Store.recover() or restart. Inspect projection_pending and the attempt history before reopening work. A failed case must stay unavailable while unrelated cases can reopen.
4. For a restricted assignee, use the administrator-only POST /api/cases/{case}/reassign/{reviewer_id} with a documented reason only after independent authorization has been restored. This operation explicitly restores that previously granted reviewer's access and assigns the pending referral. It refuses the original reviewer. With only two demo reviewers the case must remain on hold if the second is unavailable.
5. The simulator advances trusted receipt time by one microsecond beyond the current case cutoff for each new upload. It also stores wall-clock receipt time and producer separately. Historic uploads without a timestamp use the available snapshot time. Original dates cannot be reconstructed from erased records.

## Reproduction

Run from the repository root after the [local service and asset setup](PHASE7.md#reproduction). The full evaluation refreshes generated reports. The phase7.json filename remains for compatibility with existing tools.

```sh
.venv/bin/ruff check .
.venv/bin/ruff format --check .
uv lock --check
.venv/bin/python -m unittest tests.test_phase8
.venv/bin/python -m audit.probes
.venv/bin/python -m evaluation.check --full
npm --prefix frontend run build
npm --prefix frontend test
.venv/bin/python -m evaluation.phase8
```

The last command builds reports/phase8.json after checking the runtime digest, study ID, regression results and browser evidence. The CI workflow also collects the original suite manifest and research report. The browser checks cover eight cases at desktop and narrow viewport sizes plus the offline review form.

## Remaining boundaries

The reviewer server remains a trusted loopback demo with two synthetic identities. Its case grants and the separate SQL investigation schema serve distinct adapters. Production identity federation, authenticated external feed attestations, distributed projection ownership and real-world validation are outside this deployment. The coverage event attests completeness through a cutoff per source and account. Detecting an omitted interval inside a falsely complete upstream attestation would require interval-level feed manifests. The paired research checks cover selected excluded metadata, and the counterevidence labels use the synthetic non-receipt complaint. They cannot establish general fairness or semantic relevance. Keep the [100 independent review packets](../review/phase7/README.md) blind until actual reviewers submit their work.
