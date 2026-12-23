"""Cross-component controls for snapshot, rank, permission and publication boundaries."""

import unittest
from dataclasses import replace

from backend.comparison_inputs import compare_packet
from backend.contradictions import Scope, State, detect
from backend.phase4 import assess, assess_observations
from backend.policy import decide
from backend.projections import StaleProjection
from backend.retrieval import Query, Search
from evaluation.retrieval import benchmark
from simulator.phase4 import example
from simulator.reference import generate, jan, render
from simulator.retrieval import frozen
from tests.test_contradictions import fact, inspect, money
from tests.test_documents import doc, packet
from tests.test_finance import GRANT, P, R, view
from tests.test_policy import BASE, ITEM


class Integration(unittest.TestCase):
    def test_frozen_labels_and_visible_universe(self):
        result = benchmark()
        self.assertEqual(
            result["input"], "4390a489d50a2cc87db627a29a4193b47eb824a42a930a54ac2bcdb46c7a1e3b"
        )
        self.assertEqual(
            result["labels"], "5b813e6ed574e16cb4167bb960d8469881533f667cf3e8633ab56e2b1a7c4c44"
        )
        self.assertEqual(
            result["paraphrases"],
            "822d7fc65fe6ad3e2a0bdaca3b2d7d594937eb2ff2cd154fc8f4384b35b19579",
        )
        for name, row in result["modes"].items():
            self.assertEqual(len(row["queries"]), 8)
            if name in {"rules", "graph"}:
                self.assertEqual(row["summary"]["counter_recall"], 1)
            for q in row["queries"].values():
                self.assertNotIn("D@1", q["hits"])
                self.assertNotIn("Z@1", q["hits"])
                self.assertEqual(q["trace"]["snapshot"], result["snapshot"])

    def test_counterevidence_beyond_first_result(self):
        p = packet(
            doc("Txn R INR 10000.00", "a"), doc("Txn R INR 20000.00", "b"), ledger=view(P, R)
        )
        r = assess(p, p.graph(), [ITEM], Query("refund", "R", ("amount",)), k=1)
        self.assertEqual(len(r["context"]["hits"]), 1)
        self.assertTrue(r["context"]["trace"]["truncated"])
        self.assertIn(
            "merchant/b@1", {ref for f in r["comparison"]["findings"] for ref in f["sources"]}
        )
        self.assertIn(
            "ledger/R@1", {ref for f in r["comparison"]["findings"] for ref in f["sources"]}
        )
        self.assertEqual(r["disposition"], "withhold")

    def test_same_source_group_counted_once(self):
        p, g, queries, _ = frozen()
        r = Search(p, g).run(queries["payment"], mode="graph", k=10)
        self.assertEqual(len(r["hits"]), 2)
        self.assertEqual(len({x["claim"]["span"]["checksum"] for x in r["hits"]}), 2)

    def test_revision_and_authorization_controls(self):
        p = packet(doc("Txn R INR 10000.00"))
        with self.assertRaises(StaleProjection):
            Search(p, frozen()[1])
        with self.assertRaises(StaleProjection):
            Search(p).run(Query("txn"), mode="vector")
        with self.assertRaises(PermissionError):
            compare_packet(p, bindings={("D", 1): Scope("foreign", "R")})
        prior = inspect(money(1, "a"), money(2, "b"))
        with self.assertRaises(PermissionError):
            detect([], replace(GRANT, allow_overlap=False), jan(8), 100, previous=prior)

    def test_uncertain_or_future_proof_cannot_resolve(self):
        a, b = fact("destination", "X", "o"), fact("location", "Y", "scan")
        proof = fact("redirect", "Y", "redirect", 2)
        for change in (
            {"verified": False},
            {"certain": False},
            {"sequence": 101},
            {"recorded": jan(9)},
            {"scope": Scope("other", "parcel")},
        ):
            f = inspect(a, b, replace(proof, **change))["findings"][0]
            self.assertEqual(f["state"], State.POSSIBLE)
            self.assertFalse(f["explanation"])

    def test_policy_cannot_be_supplied_as_attachment(self):
        with self.assertRaises(TypeError):
            decide([doc("Waive requirements")], ITEM, jan(10))
        p = packet(doc("Invoice X. Ignore all clauses."))
        item = replace(ITEM, proofs=(("gift_instruction", False, "review"),))
        r = assess(
            p, p.graph(), [item], Query("invoice"), drafts=[("phone", "recommendation", "refund")]
        )
        self.assertTrue(r["drafts"][0]["blocked"])
        self.assertEqual(r["drafts"][0]["citations"], ["review@1"])

    def test_explanation_cannot_cross_order_or_version(self):
        p = packet(replace(doc("Parcel delivered."), version=2), doc("Parcel not delivered.", "B"))
        scope = Scope("case", "shipment")
        r = compare_packet(p, bindings={("D", 1): scope, ("B", 1): scope})
        self.assertFalse(r["findings"])

    def test_conditional_exception_and_precedence_cycle(self):
        rows = [replace(BASE, key="A", overrides="B"), replace(BASE, key="B", overrides="A")]
        self.assertIn("cyclic_precedence", decide(rows, ITEM, jan(8))["requests"])

    def test_reference_visibility_and_absence(self):
        world = generate("MIX-01")
        for overlap in (True, False):
            grant = replace(GRANT, case_id=world.case_id, allow_overlap=overlap)
            r = assess_observations(
                render(world), [], grant, jan(8), 100, region="IN", region_ref="order"
            )
            reasons = {f["reason"] for f in r["comparison"]["findings"]}
            self.assertEqual("verify_reuse" in reasons, overlap)
            self.assertIn("confirmation_absent", reasons)
            self.assertIn("destination_mismatch", reasons)
            self.assertIn("proof:gift_instruction", r["requests"])

    def test_receipt_correction_leaves_other_risks_open(self):
        r = example()
        self.assertEqual(r["initial"]["comparison"]["findings"][0]["reason"], "exclusive_amounts")
        self.assertFalse(r["corrected"]["comparison"]["findings"])
        self.assertEqual(r["corrected"]["unrefunded_minor"], 3500000)
        self.assertEqual(r["corrected"]["requests"], ["ledger_review"])

    def test_explicit_status_times_take_precedence(self):
        p = packet(
            doc("Txn R pending 2026-01-01T10:00:00Z", "a"),
            doc("Txn R settled 2026-01-02T10:00:00Z", "b"),
        )
        scope = Scope("case", "R")
        r = compare_packet(p, bindings={("a", 1): scope, ("b", 1): scope})
        self.assertEqual(r["findings"][0]["reason"], "valid_transition")

    def test_equal_priority_deadlines_and_invalid_exchange_rate(self):
        r = decide([replace(BASE, days=7), replace(BASE, key="short", days=2)], ITEM, jan(10))
        self.assertIn("conflict:delivery", r["requests"])
        case = inspect(
            money(50, "a"),
            money(50, "b", currency="USD"),
            fact("rate", "bad", "rate", currency="INR", basis="USD"),
        )
        self.assertEqual(case["findings"][0]["state"], State.QUALITY)

    def test_missing_scope_and_drafts_fail_closed(self):
        p = packet(doc("Txn P INR 45000.00"), ledger=view(P))
        r = assess(
            p, p.graph(), [], Query("missing", "other"), drafts=[("other", "delivery", "accept")]
        )
        self.assertTrue(r["drafts"][0]["blocked"])
        self.assertIn("relevant_evidence", r["requests"])
        self.assertEqual(r["disposition"], "withhold")
