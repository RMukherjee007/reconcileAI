"""Integration assertions against a fresh research run, separate from the audit fixtures."""

import json
import subprocess
import sys
import unittest

from evaluation.research.population import FEATURES, ROOT
from simulator.population import checksum

MEASUREMENTS = {}


class ResearchIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, "-m", "evaluation.research"], cwd=ROOT, check=True)
        base = ROOT / "reports/research"
        cls.run_data = json.loads((base / "latest.json").read_text())
        info = cls.run_data["manifest"]
        cls.folder = base / info["id"]
        MEASUREMENTS.update(
            id=info["id"],
            human_review=info["human_review"],
            release=info["release"],
            comparison=cls.run_data["investigation"]["retain"],
            path="reports/research/latest.json",
        )

    def test_frozen_and_separated(self):
        info = self.run_data["manifest"]
        self.assertEqual(info["status"], "complete")
        self.assertFalse(info["release"])
        self.assertEqual(info["blind_digest"], checksum(ROOT / "review/phase7/packets.json"))
        self.assertEqual(info["lock"], checksum(ROOT / "uv.lock"))
        for name, h in info["outputs"].items():
            self.assertEqual(h, checksum(self.folder / name))
        stats = info["population"]
        self.assertEqual(
            stats["counts"], dict(train=1200, validation=300, calibration=200, test=200, blind=100)
        )
        self.assertEqual((stats["buyers"], stats["merchants"]), (5000, 500))
        self.assertEqual(sum(stats["overlap"].values()), 0)
        self.assertGreater(stats["future_events_excluded"], 0)
        self.assertEqual(list(FEATURES), info["queue_features"])

    def test_comparisons(self):
        experiment = self.run_data["investigation"]
        for study in ("equal", "tuned"):
            results = experiment[study]["arms"]
            self.assertEqual(set(results), set("RABCDEF"))
            for name, r in results.items():
                self.assertEqual((r["cases"], r["n"], r["failed"]), (200, 600, 0))
                self.assertIn(r["post_unsupported_rate"], (0, None))
                self.assertEqual(r["matched_pairs"]["benign_false_alarms"], 0)
                self.assertEqual(r["missed_abstentions"], 0)
                if name != "R":
                    self.assertGreater(r["tokens_per_attempt"], 0)
            self.assertEqual(results["R"]["recall"], 1)
            self.assertEqual(results["R"]["selective_accuracy"], 1)
            self.assertEqual(results["A"]["coverage"], 0)
            self.assertEqual(results["F"]["critic_checks_per_attempt"], 1)
        blind = {r["case"] for r in json.loads((ROOT / "review/phase7/packets.json").read_text())}
        drafts = [
            json.loads(line) for line in (self.folder / "drafts.jsonl").read_text().splitlines()
        ]
        self.assertEqual(len(drafts), 2800)
        for row in drafts:
            self.assertNotIn(row["case"][:16], blind)
            self.assertLessEqual(row["tokens"], 256)
            for t in row["trials"]:
                if t["final"] is not None:
                    self.assertTrue(t["refs"])
                    self.assertTrue(set(t["refs"]) <= set(row["selected"]))
                    self.assertEqual(set(t["versions"].values()), {1})

    def test_learning(self):
        data = self.run_data
        self.assertEqual(set(data["text"]), {"fine_tuned", "zero_shot", "four_shot"})
        self.assertEqual(len(data["text"]["fine_tuned"]["seed_macro_f1"]), 3)
        for metrics in data["text"].values():
            self.assertEqual(metrics["unseen_template"]["n"], 15)
            self.assertEqual(len(metrics["regular"]["per_label"]), 6)
        self.assertEqual(data["queue"]["deployment"], "withheld")
        self.assertEqual(
            set(data["queue"]["models"]),
            {"logistic", "random_forest", "xgboost", "sage", "gat", "heterogeneous"},
        )
        for m in data["queue"]["models"].values():
            self.assertEqual(m["n"] + data["queue"]["indeterminate_excluded"], 200)
            self.assertEqual(m["slices"]["cold_merchant"]["n"], m["n"])
            self.assertEqual(sum(r["n"] for r in m["bins"]), m["n"])
            self.assertEqual(len(m["seed_pr_auc"]), 3)
            self.assertTrue(0 <= m["pr_auc"] <= 1)
