# Independent review kit

Open [index.html](index.html) locally in a browser. It contains 100 frozen synthetic packets. The form runs without a web server. It has no model outputs, suggested priorities or answer key. [packets.json](packets.json) contains the same records for external tools. [annotations.csv](annotations.csv) is the blank alternative to the form.

## Reviewer instructions

1. Use a unique alias of 1–32 ASCII letters, digits, underscores or hyphens, starting with a letter or digit. Aliases differing only in capitalization count as the same reviewer. Review only the records available at each displayed cutoff. Keep the case key and packet digest unchanged.
2. Mark **Required** for evidence needed to justify the assessment and **Counter** for evidence that challenges the account under review. Both selections may apply. Select at least one required source. When using CSV, separate source references with spaces.
3. Choose **specialist** for an unresolved material conflict, including incompatible shipment records or an approved overlap needing investigation. Choose **routine** if the ledger and receipt are complete with no unresolved material issue. Choose **indeterminate** when evidence is insufficient to decide. None of these labels authorizes a financial action.
4. Write a concise reason tied to the evidence. Do not include personal details. Save each case. Export a CSV before closing the tab. Browser storage is local, depends on file permissions, and can disappear when browser data is cleared.
5. A second reviewer can inspect an independent subset using a different browser profile, a new alias and a fresh copy of the blank form. Leave unreviewed rows blank. Do not share the first person's answers before the second assessment.

## Import and reconcile

Keep all seven template columns. Each sheet must contain at least one completed assessment. For skipped cases, leave all five annotation fields blank. The importer rejects partially completed rows. Distinct aliases alone cannot establish independent authorship.

From the project root, import one sheet or two independent sheets.

```sh
.venv/bin/python -m evaluation.adjudication review-first.csv
.venv/bin/python -m evaluation.adjudication review-first.csv review-second.csv
```

The importer checks case IDs, content digests, reviewer independence, labels, citations and rationales. It writes versioned summaries to `reports/reviews/`. Any difference in priority or either citation set counts as disagreement. The importer leaves those cases unresolved. Keep the original exports unchanged and re-import corrected copies after resolving disagreements. A complete sheet is only a candidate for a release audit. Importing it never enables a model or changes training inputs.

The frozen sample is separate from the 200 automatically scored disputes. Keep completed review sheets private and outside source control. The [research protocol](../../docs/VALIDATION.md) describes the separate human evidence requirement.
