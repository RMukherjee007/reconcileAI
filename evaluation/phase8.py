"""Verify the full run and browser evidence before publishing a compact Phase 8 summary."""

import json
from pathlib import Path

from backend.runtime import source_digest

ROOT = Path(__file__).resolve().parents[1]


def summary():
    def read(name):
        return json.loads((ROOT / "reports" / name).read_text())

    run = read("phase7.json")
    browser = read("browser.json")
    study = read("research/latest.json")
    tests = [k for k in run["tests"] if k.startswith("tests.test_phase8.")]
    if not (
        run["passed"]
        and run["full"]
        and run["runtime_digest"] == source_digest()
        and len(tests) >= 17
        and all(run["tests"][k] == "passed" for k in tests)
        and run["catalogue_checks"] == 300
        and run["study"]["id"] == study["manifest"]["id"]
        and browser["passed"]
        and browser["offlineReviewForm"]
        and {"MIX-11", "MIX-22", "MIX-41"} <= set(browser["cases"])
    ):
        raise ValueError("Fresh full evaluation and Phase 8 browser results required")
    fields = (
        "timestamp",
        "tests_run",
        "catalogue_checks",
        "research_checks",
        "functional_checks",
        "study",
        "runtime_digest",
        "research_release",
    )
    scores = (
        "final_assertions",
        "post_unsupported_rate",
        "citation_precision",
        "citation_recall",
        "counter_recall",
    )
    return {
        **{k: run[k] for k in fields},
        "regressions": sorted(tests),
        "browser": browser,
        "paired_controls": study["queue"]["counterfactuals"],
        "equal_budget": {
            k: {m: r[m] for m in scores} for k, r in study["investigation"]["equal"]["arms"].items()
        },
    }


if __name__ == "__main__":
    data = summary()
    (ROOT / "reports" / "phase8.json").write_text(json.dumps(data, indent=2) + "\n")
    print(f"Verified {len(data['regressions'])} Phase 8 regressions in {data['tests_run']} tests")
