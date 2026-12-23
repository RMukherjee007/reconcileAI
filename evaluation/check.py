"""Audit phase gates separately from product-level end-to-end acceptance."""

import argparse
import json
import re
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

from backend.runtime import source_digest
from evaluation.paths import measure
from evaluation.retrieval import benchmark, full_benchmark
from simulator.population import checksum
from simulator.reference import SCENARIOS

ROOT = Path(__file__).resolve().parents[1]
COUNTS = {
    "FIN": 35,
    "TIM": 25,
    "DOC": 25,
    "ENT": 25,
    "CON": 30,
    "POL": 20,
    "AGT": 25,
    "SAF": 20,
    "ML": 20,
    "OPS": 15,
    "REV": 15,
    "MIX": 45,
}
LINKS = {
    "SAF-06": [
        "tests.test_contracts.ContractTests.test_private_text_is_omitted_but_manifest_detects_revision"
    ],
    "TIM-08": ["tests.test_reference.ReferenceTests.test_MIX_03"],
    "TIM-18": ["tests.test_contracts.ContractTests.test_watermark_at_cutoff"],
    "TIM-23": ["tests.test_contracts.ContractTests.test_reproduction"],
    "FIN-15": ["tests.test_contracts.ContractTests.test_unresolved_money"],
    "FIN-25": ["tests.test_contracts.ContractTests.test_unresolved_money"],
    "SAF-17": [
        "tests.test_contracts.ContractTests.test_only_aggregate_overlap_signal",
        "tests.test_contracts.ContractTests.test_reuse_signal_requires_permission",
    ],
    **{
        key: ["tests.test_reference.ReferenceTests.test_" + key.replace("-", "_")]
        for key in SCENARIOS
    },
}
PHASE2 = {
    **{f"FIN-{i:02}": "tests.test_finance.FinancialCases" for i in range(1, 36)},
    **{f"TIM-{i:02}": "tests.test_timing.TemporalCases" for i in range(1, 26)},
    "MIX-02": "tests.test_finance.FinancialCases",
}
PHASE3 = {
    **{f"DOC-{i:02}": "tests.test_documents.DocumentCases" for i in range(1, 26)},
    **{f"ENT-{i:02}": "tests.test_entities.EntityCases" for i in range(1, 26)},
}
PHASE4 = {
    **{f"CON-{i:02}": "tests.test_contradictions.ContradictionCases" for i in range(1, 31)},
    **{f"POL-{i:02}": "tests.test_policy.PolicyCases" for i in range(1, 21)},
}
PHASE5 = {
    **{f"AGT-{i:02}": "tests.test_agents.AgentCases" for i in range(1, 26)},
    **{f"SAF-{i:02}": "tests.test_safety.SafetyCases" for i in range(1, 21)},
}
PHASE6 = {
    f"{suite}-{i:02}": "tests.test_delivery.DeliveryCases"
    for suite in ("OPS", "REV", "MIX")
    for i in range(1, COUNTS[suite] + 1)
}
PHASE7 = {f"ML-{i:02}": "tests.test_research.ResearchCases" for i in range(1, 21)}
for key, suite in (PHASE2 | PHASE3 | PHASE4 | PHASE5 | PHASE6 | PHASE7).items():
    LINKS.setdefault(key, []).append(f"{suite}.test_{key.replace('-', '_')}")


def catalogue():
    text = (ROOT / "docs/SCENARIOS.md").read_text(encoding="utf-8")
    matches = re.findall(r"^\| ([A-Z]+-\d{2}) \| (Demo|Full) \| ([^|]+) \| ([^|]+) \|$", text, re.M)
    entries = {
        key: {"scope": scope, "fixture": fixture, "assertion": expected}
        for key, scope, fixture, expected in matches
    }
    required = {f"{suite}-{i:02}" for suite, n in COUNTS.items() for i in range(1, n + 1)}
    if (
        len(matches) != 300
        or entries.keys() != required
        or not LINKS.keys() <= required
        or sum(row["scope"] == "Demo" for row in entries.values()) != 57
        or any(entries[key]["scope"] != "Demo" for key in SCENARIOS)
    ):
        raise ValueError("Missing, duplicate or misclassified scenario")
    return entries


class Results(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.status = {}

    def addSuccess(self, test):
        super().addSuccess(test)
        self.status[test.id()] = "passed"

    def stopTest(self, test):
        self.status.setdefault(test.id(), "failed")
        super().stopTest(test)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full",
        action="store_true",
        help="Audit the population, databases and local retrieval models",
    )
    args = parser.parse_args()
    entries = catalogue()
    demo = {k: v for k, v in entries.items() if v["scope"] == "Demo"}
    smoke = unittest.defaultTestLoader.loadTestsFromNames(
        sorted({name for k in demo for name in LINKS[k]})
    )
    milestone = unittest.TextTestRunner(resultclass=Results).run(smoke)
    demo_passed = sum(all(milestone.status.get(t) == "passed" for t in LINKS[k]) for k in demo)
    print(f"Demo milestone {demo_passed}/57", flush=True)
    tests = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    population = None
    if args.full:
        from evaluation.agent_checks import MEASUREMENTS
        from evaluation.population import verify
        from evaluation.research_checks import MEASUREMENTS as RESEARCH

        tests.addTests(unittest.defaultTestLoader.loadTestsFromName("evaluation.research_checks"))

        population = verify()
        tests.addTests(unittest.defaultTestLoader.loadTestsFromName("evaluation.delivery_checks"))
        tests.addTests(unittest.defaultTestLoader.loadTestsFromName("evaluation.pg_checks"))
        tests.addTests(unittest.defaultTestLoader.loadTestsFromName("evaluation.phase3_checks"))
        tests.addTests(unittest.defaultTestLoader.loadTestsFromName("evaluation.agent_checks"))
    result = unittest.TextTestRunner(resultclass=Results, verbosity=2).run(tests)
    for test, _ in result.skipped:
        result.status[test.id()] = "skipped"
    for test, _ in result.errors:
        result.status[test.id()] = "error"
    for key, entry in entries.items():
        entry["checks"] = {name: result.status.get(name, "missing") for name in LINKS.get(key, [])}
        entry["level"] = (
            "research_audit"
            if key in PHASE7
            else "api"
            if key.startswith("MIX-")
            else "service"
            if key in PHASE6
            else "agent"
            if key.startswith("AGT-")
            else "safety"
            if key in PHASE5
            else "policy"
            if key.startswith("POL-")
            else "contradiction"
            if key in PHASE4
            else "evidence"
            if key in PHASE3
            else "ledger"
            if key in PHASE2
            else "reference"
            if key in SCENARIOS
            else "component"
            if key in LINKS
            else "planned"
        )
        if key in PHASE2:
            entry["phase2_check"] = (
                "passed" if set(entry["checks"].values()) == {"passed"} else "failed"
            )
        if key in PHASE3:
            entry["phase3_check"] = (
                "passed" if set(entry["checks"].values()) == {"passed"} else "failed"
            )
        if key in PHASE4:
            entry["phase4_check"] = (
                "passed" if set(entry["checks"].values()) == {"passed"} else "failed"
            )
        if key in PHASE5:
            entry["phase5_check"] = (
                "passed" if set(entry["checks"].values()) == {"passed"} else "failed"
            )
        passed = set(entry["checks"].values()) == {"passed"}
        if key in PHASE6:
            entry["phase6_check"] = "passed" if passed else "failed"
        if key in PHASE7:
            entry["phase7_check"] = "passed" if passed else "failed"
        entry["acceptance"] = "automated_pass" if passed else "open"
    functional = sum(
        v["acceptance"] == "automated_pass" for k, v in entries.items() if not k.startswith("ML-")
    )
    research = sum(entries[k]["phase7_check"] == "passed" for k in PHASE7)
    ok = (
        demo_passed == 57
        and functional == 280
        and research == 20
        and result.wasSuccessful()
        and not result.skipped
        and all(
            value == "passed" for entry in entries.values() for value in entry["checks"].values()
        )
    )
    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "passed": bool(ok),
        "full": args.full,
        "evaluation": "phase7-v1",
        "research_checks": research,
        "catalogue_checks": functional + research,
        "study": RESEARCH if args.full else None,
        "research_release": False,
        "demo_checks": demo_passed,
        "demo_results": milestone.status,
        "functional_checks": functional,
        "delivery_checks": {
            suite: sum(
                entries[k]["phase6_check"] == "passed" for k in PHASE6 if k.startswith(suite)
            )
            for suite in ("OPS", "REV", "MIX")
        },
        "agent_checks": sum(
            entries[key]["phase5_check"] == "passed" for key in PHASE5 if key.startswith("AGT-")
        ),
        "safety_checks": sum(
            entries[key]["phase5_check"] == "passed" for key in PHASE5 if key.startswith("SAF-")
        ),
        "local_reporting": MEASUREMENTS if args.full else None,
        "policy_checks": sum(
            entries[key]["phase4_check"] == "passed" for key in PHASE4 if key.startswith("POL-")
        ),
        "contradiction_checks": sum(
            entries[key]["phase4_check"] == "passed" for key in PHASE4 if key.startswith("CON-")
        ),
        "retrieval": full_benchmark() if args.full else benchmark(),
        "evidence_checks": sum(entry.get("phase3_check") == "passed" for entry in entries.values()),
        "paths": measure(),
        "assets": json.loads((ROOT / "evaluation/assets.json").read_text()),
        "projection_integration": result.status.get(
            "evaluation.phase3_checks.ProjectionChecks.test_evidence_round_trip", "not_run"
        ),
        "ledger_checks": sum(entry.get("phase2_check") == "passed" for entry in entries.values()),
        "python": sys.version.split()[0],
        "seed": 42,
        "runtime_digest": source_digest(),
        "lock_digest": checksum(ROOT / "uv.lock"),
        "migration_digests": {
            p.name: checksum(p) for p in sorted((ROOT / "migrations").glob("*.sql"))
        },
        "tests_run": result.testsRun,
        "tests": result.status,
        "population": population,
        "scenarios": entries,
    }
    path = ROOT / "reports" / ("phase7.json" if args.full else "unit.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    if ok and args.full:
        from evaluation.delivery import export

        export(report, path.parent)
    print(
        f"Functional coverage {functional}/280, research audits {research}/20, catalogue {functional + research}/300"
    )
    print(
        f"Results saved to {path}. {report['ledger_checks']}/61 ledger checks and {report['evidence_checks']}/50 evidence checks passed. {report['policy_checks']}/20 policy and {report['contradiction_checks']}/30 contradiction checks passed. {report['agent_checks']}/25 agent and {report['safety_checks']}/20 safety checks passed. Product-level gates remain separate."
    )
    return int(not ok)


if __name__ == "__main__":
    sys.exit(main())
