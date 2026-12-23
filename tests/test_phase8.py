"""Cross-phase regression cases from the independent audit."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from fastapi import HTTPException

from audit import probes as a
from backend.agent_tools import scoped
from backend.contradictions import Scope, Statement
from evaluation.research.arms import relevance, supported_pairs
from evaluation.research.text import audit_templates


class Hardening(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checks = a.review_checks()
        cls.ledger = a.ledger_checks()

    def test_reuse_and_restart(self):
        result = a.cycle()
        self.assertEqual(result["statuses"], [200] * 3)
        self.assertEqual(result["versions"], [2, 3])
        self.assertEqual(result["pending"], 0)
        self.assertEqual(result["restart"], "ok")
        self.assertEqual(result["cutoff"], result["recorded"])

    def test_repair_legacy_tombstone(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "store"
            store = a.Store(path)
            with store.edit(a.CONTROL, write=True) as d:
                d["source"]["updates"] = [
                    dict(ref="upload-1", version=2, withdrawn=w, body="" if w else "New proof")
                    for w in (True, False)
                ]
            store.close()
            store = a.Store(path)
            with store.edit(a.CONTROL) as d:
                self.assertEqual([u["version"] for u in d["source"]["updates"]], [2, 3])
                self.assertFalse(d["outbox"])
            store.close()

    def test_quarantine_isolation(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "store"
            store = a.Store(path)
            with store.edit(a.CONTROL, write=True) as d:
                d["source"]["updates"] = [
                    dict(ref="upload-1", version=1, withdrawn=True, body="invalid")
                ]
                d["outbox"] = [dict(target="graph", version=1)]
            store.close()
            store = a.Store(path)
            self.addCleanup(store.close)
            with self.assertRaises(HTTPException) as caught:
                store.investigate(a.CONTROL, "maya", "blocked", 1)
            self.assertEqual(caught.exception.status_code, 503)
            self.assertEqual(
                store.investigate("RA-4103", "maya", "live", 1)["result"]["execution"], "completed"
            )

    def test_tied_void(self):
        notice = a.e("start", "capture_notice", 1000, day=1, key="N", state="captured")
        void = a.e("void", "capture_notice", 1000, day=2, key="N", state="voided")
        settlement = a.e("part", "settlement", 300, "N", 2)
        for events in ((notice, void, settlement), (settlement, notice, void)):
            self.assertEqual(a.view(*events)["disposition"], "withhold")

    def test_void_timing(self):
        self.assertFalse(self.ledger["settlement_after_void"]["legs"])
        before = self.ledger["void_after_settlement"]
        self.assertEqual(before["legs"][0]["captured"], 300)
        self.assertFalse(before["issues"])

    def test_exposure(self):
        self.assertIn("aggregate_exposure", self.ledger["two_final_credits"]["issues"])
        self.assertIn("pending_exceeds_available", self.ledger["pending_over_capture"]["issues"])
        result = a.credit_projection()
        self.assertEqual(result["amounts"]["final_credit"], 8000000)
        self.assertEqual(result["disposition"], "escalate")

    def test_account_scope(self):
        self.assertIn("coverage_required", self.ledger["different_coverage_account"]["issues"])
        self.assertFalse(self.ledger["source_authority"]["legs"])

    def test_clause_and_delivery(self):
        self.assertEqual(self.checks["policy"]["accept"], 409)
        results = a.delivery_checks()
        for r in results.values():
            self.assertEqual(r["disposition"], "request_evidence")
        self.assertFalse(results["future"]["displayed"])

    def test_signed_positive_control(self):
        case = "RA-4122"
        source = next(src for key, _, src in a.fixtures() if key == case)
        snap = a.build(case, source, "maya", 1)[0]
        scope = Scope(case, "parcel", "O1", "phone")
        t = snap.items[0].purchase
        rows = tuple(
            Statement(scope, k, v, k, s, t, t, 1)
            for k, v, s in (
                ("destination", "North", "orders"),
                ("location", "North", "carrier"),
                ("delivery", "signed_receipt", "carrier"),
            )
        )
        good = replace(snap, supplement=rows, gaps=())
        self.assertNotIn("signed_receipt", scoped(good).gaps)
        self.assertIn("signed_receipt", scoped(replace(good, supplement=rows[:2])).gaps)

    def test_corrupt_projection(self):
        self.assertEqual(a.snapshot_check()["disposition"], "withhold")

    def test_view_parity(self):
        ui = self.checks["ui"]
        self.assertEqual(ui["report"], ui["observations"])
        self.assertEqual(len(ui["refund_rows"]), 1)
        self.assertTrue(any(e["kind"] == "replaces" for e in ui["hub_graph"]))

    def test_second_reviewer(self):
        self.assertEqual(a.repeated_advance()["original_reviewer_accept"], 403)
        self.assertIsNone(self.checks["routing"]["assigned"])
        store = a.Store()
        self.addCleanup(store.close)
        with a.api(store) as api:
            j = store.investigate(a.CONTROL, "maya", "job", 1)

            def decide(actor, action):
                return a.post(
                    api,
                    a.CONTROL,
                    "reviews",
                    actor,
                    action=action,
                    revision=store.detail(a.CONTROL, "maya")["revision"],
                    run=j["run"],
                    reason="Review proof",
                )

            self.assertEqual(decide("m", "second_review").status_code, 200)
            for route in ("restrict/noah", "reassign/noah"):
                self.assertEqual(
                    a.post(api, a.CONTROL, route, "a", reason="Grant changed").status_code, 200
                )
            self.assertEqual(decide("n", "accept").status_code, 200)

    def test_positive_grant(self):
        store = a.Store()
        self.addCleanup(store.close)
        with store.edit(a.CONTROL, write=True) as d:
            d["grants"].remove("noah")
        self.assertNotIn(a.CONTROL, [d["id"] for d in store.listing("noah")])
        with self.assertRaises(HTTPException):
            store.investigate(a.CONTROL, "noah", "blocked", 1)

    def test_watermark(self):
        self.assertTrue(a.document_limit()["last_included"])

    def test_replay(self):
        self.assertFalse(self.checks["replay"]["equivalent"])
        s = a.Store()
        self.addCleanup(s.close)
        first = s.investigate(a.CONTROL, "maya", "a", 1)
        second = s.investigate(a.CONTROL, "maya", "b", 1, replay=first["run"])
        self.assertTrue(second["equivalent"])

    def test_citation_mutations(self):
        self.assertEqual(a.metric_check()["post_unsupported_rate"], 1)
        docs = [
            dict(ref=k, source=s, version=1, recorded="1", occurred="1", body=v)
            for k, s, v in (
                ("M", "merchant", "The item has not shipped."),
                ("S", "carrier", "Delivery zone-1"),
            )
        ]
        p = SimpleNamespace(docs=docs, cutoff="2")
        trial = dict(final=1, refs=["M", "S"], versions={"M": 1, "S": 1})

        def score():
            return supported_pairs(dict(selected=["M", "S"]), trial, 1, p, "conflicting_message")

        self.assertEqual(score(), (2, True))
        self.assertNotIn("M", relevance(p)[1])
        trial["versions"]["M"] = 2
        self.assertEqual(score(), (1, False))
        docs[1]["recorded"] = "3"
        self.assertEqual(score(), (0, False))

    def test_template_controls(self):
        with self.assertRaises(ValueError):
            audit_templates([("My order 123", [])], [("My order 456", [])])
