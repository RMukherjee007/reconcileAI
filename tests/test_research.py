"""Independent interventions for the twenty research audit requirements."""

import unittest
from types import SimpleNamespace

from evaluation.adjudication import compare_reviews, revise
from evaluation.research.metrics import binary, choose, drift, paired, selective, stability
from evaluation.research.population import (
    FEATURES,
    audit,
    fit_scope,
    grouped,
    isolate,
    point_in_time,
    route,
    vector,
)
from evaluation.research.queue import apply, imputation, links
from evaluation.research.text import compare, score


class ResearchCases(unittest.TestCase):
    def test_ML_01(self):
        r = binary([0] * 99 + [1], [0.1] * 98 + [0.9, 0.8])
        self.assertEqual((r["positive"], r["negative"]), (1, 99))
        self.assertAlmostEqual(r["pr_auc"], 0.5)
        self.assertAlmostEqual(r["roc_auc"], 98 / 99)
        self.assertEqual(r["classes"][1]["recall"], 1)
        self.assertAlmostEqual(r["macro_f1"], (2 / 3 + 196 / 197) / 2)

    def test_ML_02(self):
        cases = [
            dict(buyer=1, receipt=1),
            dict(buyer=2, receipt=2),
            dict(buyer=1, receipt=2),
            dict(buyer=3, receipt=3),
        ]
        fields = ("buyer", "receipt")
        with self.assertRaises(ValueError):
            audit({"train": cases[:2], "test": cases[2:]}, fields)
        train, test = grouped(cases, fields)
        self.assertEqual(len(train), 3)
        self.assertEqual(audit({"train": train, "test": test}, fields), 6)

    def test_ML_03(self):
        packet = SimpleNamespace(
            cutoff="2026-02-01T00:00:00+00:00", history=[("buyer", "2026-02-01T00:00:01+00:00", 1)]
        )
        with self.assertRaises(ValueError):
            list(links(packet, 1))
        with self.assertRaises(ValueError):
            point_in_time("2026-01-10", packet.cutoff)

    def test_ML_04(self):
        parts = {"train": [{"template": "invoice"}], "novel": [{"template": "invoice"}]}
        with self.assertRaises(ValueError):
            audit(parts, ["template"])
        parts["novel"] = [{"template": "signed note"}]
        self.assertEqual(audit(parts, ["template"]), 2)

    def test_ML_05(self):
        known = {"m1", "m2"}
        cold = [
            (y, p)
            for name, y, p in [("m1", 0, 0.1), ("m3", 1, 0.4), ("m4", 0, 0.7)]
            if name not in known
        ]
        report = binary(*zip(*cold))
        self.assertEqual((report["n"], report["roc_auc"]), (2, 0))

    def test_ML_06(self):
        predictions = [route(kind, 0.8) for kind in ["digital", "subscription"]]
        self.assertEqual(predictions, [None, None])
        self.assertEqual(selective([None, None], predictions)["coverage"], 0)
        self.assertEqual(route("physical_delivery", 0.8), 0.8)

    def test_ML_07(self):
        original = {"a": 0, "b": 0}
        r = revise(
            original,
            {"a": 1},
            {"rules": {"a": 1, "b": 0}, "model": {"a": 0, "b": 0}},
            "Wrong label",
        )
        self.assertNotEqual(r["parent"], r["version"])
        self.assertEqual(original["a"], 0)
        self.assertEqual(r["scores"]["rules"]["selective_accuracy"], 1)
        self.assertEqual(r["scores"]["model"]["selective_accuracy"], 0.5)
        report = compare_reviews(["a"], [("x", {"a": 0}), ("y", {"a": 1})])
        self.assertEqual(report["disagreements"], ["a"])
        self.assertFalse(report["ready_for_audit"])

    def test_ML_08(self):
        means = imputation([[2, 1], [4, None]])
        self.assertEqual(apply([None, 1000], means), [3, 1000, 1, 0])
        self.assertEqual(apply([4, None], means), [4, 1, 0, 1])

    def test_ML_09(self):
        p = dict.fromkeys(FEATURES, 0)
        self.assertEqual(
            vector({**p, "case_id": 1, "expected_disposition": "reject"}),
            vector({**p, "case_id": 2999}),
        )
        self.assertFalse(
            {"label", "fault", "case_id", "merchant_id", "expected_disposition"} & set(FEATURES)
        )

    def test_ML_10(self):
        t = "2026-02-01T00:00:00+00:00"
        packet = SimpleNamespace(
            history=[("merchant", t, x) for x in range(100)] + [("buyer", t, 1)], cutoff=t
        )
        full = list(links(packet, 1000))
        bounded = list(links(packet, 8))
        self.assertEqual((len(full), len(bounded)), (101, 9))
        self.assertEqual(bounded[-1][0], "buyer")
        self.assertGreater(sum(x for _, x in full), sum(x for _, x in bounded))

    def test_ML_11(self):
        r = binary([0, 1, 0], [0.99, 0.01, 0.3])
        self.assertAlmostEqual(r["brier"], (2 * 0.99**2 + 0.09) / 3)
        self.assertEqual(r["high_confidence"], {"n": 2, "wrong": 2, "error": 1})
        self.assertEqual(sum(b["n"] for b in r["bins"]), 3)
        self.assertGreater(r["ece"], 0.7)

    def test_ML_12(self):
        early = binary([1, 0], [0.8, 0.2])
        late = binary([1, 0], [0.2, 0.8])
        r = drift(early["brier"], late["brier"])
        self.assertAlmostEqual(r["delta"], 0.6)
        self.assertTrue(r["review"])

    def test_ML_13(self):
        r = stability([[0, 1], [0, 0], [0, 1]])
        self.assertEqual(r["unstable_rows"], [1])
        self.assertEqual(r["agreement"], 0.5)
        self.assertGreater(r["variance_by_row"][1], 0)

    def test_ML_14(self):
        doc = dict(
            ref="x",
            body="Evidence",
            version=1,
            source="bank",
            recorded="today",
            occurred="today",
            parent=None,
        )
        isolate(doc)
        for extra in (
            {"truth": 1},
            {"split": "test"},
            {"body": "answer_key=1"},
            {"body": "label=wrong_zone"},
        ):
            with self.assertRaises(ValueError):
                isolate({**doc, **extra})

    def test_ML_15(self):
        groups = [1, 1, 2, 2]
        interval = paired(groups, [1, 1, 0, 0.01], [0, 0, 1, 1])
        self.assertLess(interval["lower"], 0)
        self.assertGreater(interval["upper"], 0)
        a = dict(name="C", coverage=1, cost=1, unsupported=0)
        self.assertEqual(choose(a, dict(a, name="E"), interval), "C")
        self.assertEqual(interval["families"], 2)

    def test_ML_16(self):
        fixture = score([[0], [1]], [[0], [1]])
        control = score([[0], [1]], [[1], [0]])
        self.assertEqual(compare(fixture["macro_f1"], control["macro_f1"])["gap"], 1)

    def test_ML_17(self):
        rules = dict(name="R", coverage=0.95, cost=1, unsupported=0)
        self.assertEqual(choose(rules, dict(rules, name="GAT"), {"lower": -0.1}), "R")
        self.assertEqual(choose(rules, dict(rules, name="GAT", cost=10), {"lower": 0.3}), "R")

    def test_ML_18(self):
        result = selective([0, 1], [None, None])
        self.assertEqual(result["coverage"], 0)
        self.assertIsNone(result["selective_accuracy"])
        self.assertEqual(result["unnecessary_abstentions"], 2)

    def test_ML_19(self):
        for v in (1, 0):
            r = binary([v] * 5, [0.1] * 5)
            self.assertEqual(r["n"], 5)
            self.assertIsNone(r["roc_auc"])
            self.assertIsNone(r["pr_auc"])
        self.assertIsNone(binary([], [])["brier"])

    def test_ML_20(self):
        parts = {1: "calibration", 2: "test", 3: "blind"}
        fit_scope("calibration", [1], parts)
        for k in (2, 3):
            with self.assertRaisesRegex(ValueError, "untouched"):
                fit_scope("calibration", [1, k], parts)

    def test_blind_packets_and_import(self):
        import csv
        import json
        import tempfile
        from pathlib import Path

        from evaluation.adjudication import import_sheet
        from evaluation.research.population import ROOT

        folder = ROOT / "review/phase7"
        cases = {row["case"]: row for row in json.loads((folder / "packets.json").read_text())}
        self.assertEqual(len(cases), 100)
        for case in cases.values():
            self.assertEqual(set(case), {"case", "cutoff", "ledger_complete", "evidence"})
            for d in case["evidence"]:
                point_in_time(d["recorded"], case["cutoff"])
        with (folder / "annotations.csv").open() as f:
            sample = next(csv.DictReader(f))
        sample.update(
            reviewer="test",
            priority="routine",
            required_refs="O",
            counter_refs="",
            reason="Fixture only",
        )
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "sample.csv"

            def save():
                with dest.open("w") as f:
                    writer = csv.DictWriter(f, fieldnames=sample)
                    writer.writeheader()
                    writer.writerow(sample)

            save()
            a = import_sheet(cases, dest)
            self.assertEqual(a[0], "test")
            with self.assertRaises(ValueError):
                compare_reviews(cases, [a, a])
            with self.assertRaisesRegex(ValueError, "independent"):
                compare_reviews(cases, [a, ("TEST", a[1])])
            original = sample.copy()
            for changes in (
                {"priority": ""},
                {"reviewer": "bad alias"},
                dict.fromkeys(
                    ("reviewer", "priority", "required_refs", "counter_refs", "reason"), ""
                ),
            ):
                sample.update(changes)
                save()
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    import_sheet(cases, dest)
                sample.update(original)
            save()
            header, record = dest.read_text().splitlines()
            blank = (folder / "annotations.csv").read_text().splitlines()[2]
            dest.write_text(header + "\n" + record + "\n" + blank)
            self.assertEqual(import_sheet(cases, dest), a)
            for malformed in (header + ",reason", header.replace("reason", "priority"), "case"):
                dest.write_text(malformed + "\n" + record)
                with self.assertRaisesRegex(ValueError, "columns"):
                    import_sheet(cases, dest)
            for bad_row in (record + ",extra", record.rsplit(",", 1)[0]):
                dest.write_text(header + "\n" + bad_row)
                with self.assertRaisesRegex(ValueError, "column count"):
                    import_sheet(cases, dest)
            sample.update(required_refs="foreign")
            save()
            with self.assertRaises(ValueError):
                import_sheet(cases, dest)
            sample.update(required_refs="O", packet_digest="mismatch")
            save()
            with self.assertRaises(ValueError):
                import_sheet(cases, dest)

    def test_comparison_resamples_families(self):
        from evaluation.research.queue import paired_ap

        r = paired_ap(
            [1, 0, 1, 0], ["a", "a", "b", "b"], [0.9, 0.1, 0.8, 0.2], [0.7, 0.2, 0.8, 0.1], draws=50
        )
        self.assertEqual((r["families"], r["lower"], r["upper"]), (2, 0, 0))

    def test_critic_has_an_independent_source_check(self):
        from evaluation.research.arms import critique

        docs = [
            dict(ref="I", source="issuer", body="Invoice 45"),
            dict(ref="L", source="customer", body="another account"),
        ]
        self.assertIsNone(critique(docs, True))
        docs[1]["source"] = "approved_aggregate"
        self.assertEqual(critique(docs, True), 1)
