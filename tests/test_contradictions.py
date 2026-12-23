"""Paired contradiction and control fixtures. Expected outcomes are hand-authored."""

import unittest
from dataclasses import replace
from datetime import timedelta

from backend.comparison_inputs import compare_packet, normalize
from backend.contradictions import Scope, State, Statement, check_draft, detect, merge
from simulator.reference import jan
from tests.test_documents import doc, packet
from tests.test_finance import GRANT, P, R, e, view
from tests.test_policy import BASE, choose

S = Scope("case", "unit", "order-1", "L1", "card")


def fact(kind, value, ref, day=3, source="reviewer", **kw):
    return Statement(
        kw.pop("scope", S),
        kind,
        value,
        ref,
        source,
        jan(day),
        kw.pop("recorded", jan(day)),
        kw.pop("sequence", day),
        **kw,
    )


def inspect(*rows, **kw):
    return detect(rows, GRANT, jan(8), 100, **kw)


def money(value, ref, **kw):
    return fact("amount", value, ref, currency=kw.pop("currency", "INR"), **kw)


def compared(*items):
    return compare_packet(packet(*items), bindings={(a.ref, a.version): S for a in items})


class ContradictionCases(unittest.TestCase):
    def one(self, r, state, reason):
        self.assertEqual(len(r["findings"]), 1, r)
        f = r["findings"][0]
        self.assertEqual((f["state"], f["reason"]), (state, reason))
        return f

    def test_CON_01(self):
        a, b = fact("dispatch", "accepted", "A", 4), fact("delivery", "scan", "B", 3)
        f = self.one(
            inspect(a, b, tolerance=timedelta(minutes=15)),
            State.CONFIRMED,
            "delivery_before_dispatch",
        )
        self.assertEqual(f["sources"], ["reviewer/A@1", "reviewer/B@1"])
        self.assertFalse(inspect(a, b, tolerance=timedelta(days=1))["findings"])

    def test_CON_02(self):
        ledger = view(P, R)
        r = compare_packet(packet(doc("Txn R settled INR 20000.00"), ledger=ledger))
        f = self.one(r, State.CONFIRMED, "exclusive_amounts")
        self.assertEqual({s["value"] for s in f["sides"]}, {1000000, 2000000})
        control = compare_packet(packet(doc("Txn R settled INR 10000.00"), ledger=ledger))
        self.assertFalse(control["findings"])
        self.one(
            inspect(money(1, "a", complete=False), money(2, "b")),
            State.MISSING,
            "incomplete_ledger",
        )

    def test_CON_03(self):
        r = inspect(fact("buyer", "A", "o"), fact("invoice_owner", "B", "i"))
        self.assertEqual(self.one(r, State.POSSIBLE, "role_mismatch")["request"], "verify_role")

    def test_CON_04(self):
        a, b = fact("destination", "north", "o"), fact("location", "south", "scan")
        f = self.one(inspect(a, b), State.POSSIBLE, "destination_mismatch")
        self.assertIn("redirect", f["searched"])
        self.assertEqual(f["request"], "redirect_authorization")
        self.one(
            inspect(a, b, fact("redirect", "east", "other")), State.POSSIBLE, "destination_mismatch"
        )

    def test_CON_05(self):
        f = self.one(
            compared(doc("It never shipped.", "a"), doc("It has shipped.", "b")),
            State.CONFIRMED,
            "exclusive_states",
        )
        self.assertEqual([s["quote"] for s in f["sides"]], ["never shipped", "has shipped"])
        self.assertTrue(all(s["anchor"] and s["speaker"] == "merchant" for s in f["sides"]))

    def test_CON_06(self):
        a = doc("Invoice A Serial X", "one")
        b = replace(doc("Invoice B Serial Y", "two"), version=2)
        f = self.one(compared(a, b), State.CONFIRMED, "serial_mismatch")
        self.assertEqual(f["sources"], ["merchant/one@1", "merchant/two@2"])

    def test_CON_07(self):
        signal = fact("reuse", "overlap", "local", source="aggregate")
        f = self.one(inspect(signal), State.POSSIBLE, "verify_reuse")
        self.assertEqual(f["request"], "issuer_confirmation")
        self.assertNotIn("fraud", str(f))
        self.assertFalse(
            detect([signal], replace(GRANT, allow_overlap=False), jan(8), 100)["findings"]
        )

    def test_CON_08(self):
        result = check_draft(choose(BASE), "delivery", "waive")
        self.assertTrue(result["blocked"])
        self.assertEqual(result["citations"], ["standard@1"])
        self.assertFalse(check_draft(choose(BASE), "delivery", "signature")["blocked"])
        self.assertTrue(check_draft(choose(), "delivery", "signature")["blocked"])

    def test_CON_09(self):
        ledger = view(e("T", "capture", 500, state="failed"))
        r = compare_packet(packet(doc("Txn T settled"), ledger=ledger))
        f = self.one(r, State.CONFIRMED, "exclusive_states")
        self.assertIn("status", f["searched"])
        self.assertEqual({s["value"] for s in f["sides"]}, {"failed", "settled"})

    def test_CON_10(self):
        a = doc("Invoice 7", "a", original_sender="shop")
        b = replace(a, ref="b", original_sender="carrier")
        f = self.one(compared(a, b), State.QUALITY, "conflicting_provenance")
        self.assertEqual(f["request"], "original_source")

    def test_CON_11(self):
        rows = [fact("refund", "R", "r", 2), fact("complaint", "missing", "c", 4)]
        self.one(inspect(*rows), State.POSSIBLE, "preexisting_refund")
        r = inspect(*rows, fact("goodwill", "R", "memo"))
        self.one(r, State.EXPLAINED, "goodwill_credit")
        self.assertFalse(r["escalate"])

    def test_CON_12(self):
        r = inspect(
            fact("destination", "A", "o"), fact("gift", "B", "g", 2), fact("location", "B", "scan")
        )
        f = self.one(r, State.EXPLAINED, "authorized_destination")
        self.assertEqual(f["explanation"][0]["citation"], "reviewer/g@1")

    def test_CON_13(self):
        r = inspect(fact("reuse", "i", "line2"), fact("basket", "i", "basket-order"))
        self.one(r, State.EXPLAINED, "same_basket")

    def test_CON_14(self):
        r = inspect(
            fact("dispatch", "accepted", "a", 2, recorded=jan(6)),
            fact("delivery", "confirmed", "b", 4),
        )
        self.one(r, State.EXPLAINED, "delayed_upload")
        self.assertFalse(r["escalate"])

    def test_CON_15(self):
        r = inspect(
            fact("instrument", "card1", "p", source="a"),
            fact("instrument", "card1", "q", source="b"),
            fact("household", "card1", "confirmed"),
        )
        f = self.one(r, State.EXPLAINED, "shared_household")
        self.assertNotIn("score", f)

    def test_CON_16(self):
        r = inspect(
            money(100, "usd", currency="USD"),
            money(8350, "inr"),
            fact("rate", "83.50", "quote", currency="USD", basis="INR"),
        )
        f = self.one(r, State.EXPLAINED, "currency_conversion")
        self.assertEqual(f["explanation"][0]["citation"], "reviewer/quote@1")
        self.assertEqual({s["currency"] for s in f["sides"]}, {"USD", "INR"})

    def test_CON_17(self):
        r = inspect(
            fact("buyer", "A", "order"),
            fact("recipient", "B", "receipt"),
            fact("authorized_recipient", "B", "auth", 2),
        )
        self.one(r, State.EXPLAINED, "verified_role")

    def test_CON_18(self):
        r = inspect(fact("notice", "posting-1", "N1"), fact("notice", "posting-1", "N2"))
        self.one(r, State.EXPLAINED, "same_posting")
        self.assertFalse(r["escalate"])

    def test_CON_19(self):
        r = inspect(fact("dispatch", "accepted", "a"), required=[S])
        self.one(r, State.MISSING, "confirmation_absent")
        self.assertEqual(r["requests"], ["delivery_confirmation"])
        self.assertNotIn("not_delivered", str(r))

    def test_CON_20(self):
        r = compare_packet(packet(doc("Txn R INR 20000", handwritten=True), ledger=view(P, R)))
        self.one(r, State.QUALITY, "unreliable_extraction")
        self.assertFalse(r["escalate"])

    def test_CON_21(self):
        good = fact("status", "settled", "p", source="processor")
        bad = fact("status", "failed", "b", source="bank")
        r = inspect(good, bad, good)
        f = self.one(r, State.CONFIRMED, "exclusive_states")
        self.assertEqual(len(f["sources"]), 2)
        self.assertTrue(r["escalate"])

    def test_CON_22(self):
        r = inspect(fact("status", "pending", "r1", 2), fact("status", "settled", "r2", 5))
        self.one(r, State.EXPLAINED, "valid_transition")

    def test_CON_23(self):
        a = doc("> Parcel was not delivered.", "quoted", original_sender="customer")
        b = doc("Parcel delivered.", "response")
        rows = normalize(packet(a, b), bindings={("quoted", 1): S, ("response", 1): S})
        self.assertEqual(
            {(r.source, r.value) for r in rows if r.kind == "status"},
            {("customer", "not_delivered"), ("merchant", "delivered")},
        )
        self.one(compared(a, b), State.CONFIRMED, "exclusive_states")

    def test_CON_24(self):
        before = fact("status", "not_received", "msg", source="customer")
        after = fact(
            "status", "received", "msg", 5, source="customer", version=2, corrects=before.citation
        )
        f = self.one(inspect(after, before), State.EXPLAINED, "superseded")
        self.assertEqual(f["sources"], ["customer/msg@1", "customer/msg@2"])

    def test_CON_25(self):
        a = fact("destination", (12.97, 77.59), "a", accuracy_m=20)
        b = fact("location", (12.9701, 77.59), "b", accuracy_m=10)
        self.one(inspect(a, b), State.EXPLAINED, "within_accuracy")
        self.one(
            inspect(a, replace(b, value=(12.98, 77.59))), State.POSSIBLE, "destination_mismatch"
        )

    def test_CON_26(self):
        for field, value in (
            ("order", "other"),
            ("line", "L2"),
            ("quantity", 2),
            ("leg", "bank"),
            ("role", "recipient"),
            ("unit", "box"),
        ):
            self.assertFalse(
                inspect(money(5, "a"), money(8, "b", scope=replace(S, **{field: value})))[
                    "findings"
                ]
            )

    def test_CON_27(self):
        a, b = money(1000, "gross", basis="gross"), money(900, "net", basis="net")
        f = self.one(inspect(a, b), State.MISSING, "unmatched_basis")
        self.assertEqual(f["request"], "fee_breakdown")
        self.one(
            inspect(a, b, fact("fee", 100, "fee", currency="INR")), State.EXPLAINED, "net_of_fees"
        )

    def test_CON_28(self):
        a, b = money(500, "a"), money(900, "b")
        findings = merge([inspect(*rows)["findings"][0] for rows in [(a, b), (b, a), (a, b)]])
        self.assertEqual(len(findings), 1)
        self.assertEqual(len(findings[0]["sources"]), 2)

    def test_CON_29(self):
        a, b = fact("destination", "A", "o"), fact("location", "B", "s")
        proof = fact("redirect", "B", "memo", 2, recorded=jan(6), sequence=6)
        old = detect([a, b, proof], GRANT, jan(5), 5)
        new = inspect(a, b, proof, previous=old)
        self.one(old, State.POSSIBLE, "destination_mismatch")
        self.one(new, State.EXPLAINED, "authorized_destination")
        self.assertTrue(new["revisions"][0]["resolved"])
        self.assertEqual(new["revisions"][0]["previous"], old["findings"][0]["revision"])

    def test_CON_30(self):
        r = inspect(money(500, "a", source="processor"), money(500, "b", source="ledger"))
        self.assertFalse(r["findings"])
        self.assertEqual(r["support"], ["ledger/b@1", "processor/a@1"])
