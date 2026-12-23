"""FIN-01 through FIN-35 and the independently calculated WP2 exit case."""

import random
import unittest
from dataclasses import replace

from backend.events import Fact, Part, Rate, display, split
from backend.ledger import report
from backend.temporal import Grant
from simulator.ledger import mixed_packet
from simulator.reference import jan

GRANT = Grant("reviewer", "case", True)


def e(ref, kind, amount=0, parent=None, day=2, **kw):
    return Fact(
        "case",
        ref,
        kind,
        kw.pop("key", ref),
        kw.pop("occurred", jan(day).isoformat()),
        kw.pop("recorded", jan(day)),
        kw.pop("sequence", day),
        amount=amount,
        parent=parent,
        **kw,
    )


def view(*events, day=8, mark=100):
    covered = e("H" + str(day), "coverage", day=day, state="complete")
    return report([*events, covered], GRANT, jan(day), mark)


def codes(packet):
    return {issue["reason"] for issue in packet["issues"]}


def refs(packet):
    return [item["ref"] for item in packet["timeline"]]


P = e("P", "capture", 4500000, day=1, line="phone")
R = e("R", "refund", 1000000, "P")
PARTS = (Part("phone", 4000000), Part("case", 500000))
BASKET = replace(P, parts=PARTS, line="")


class FinancialCases(unittest.TestCase):
    def test_FIN_01(self):
        leg = view(P, replace(R, amount=400000), e("b", "refund", 600000, "P"))["legs"][0]
        self.assertEqual((leg["refunded"], leg["unrefunded"]), (1000000, 3500000))

    def test_FIN_02(self):
        leg = view(P, replace(R, state="pending"))["legs"][0]
        self.assertEqual((leg["pending"], leg["unrefunded"]), (1000000, 4500000))

    def test_FIN_03(self):
        reversal = e("v", "refund_reversal", 500000, "R", 3)
        packet = view(P, replace(R, amount=500000), reversal, reversal)
        self.assertEqual(packet["legs"][0]["unrefunded"], 4500000)
        self.assertEqual(packet["timeline"][2]["parent"], "R")

    def test_FIN_04(self):
        packet = view(P, P)
        self.assertIn((P.identity, 2), packet["attempts"])
        self.assertEqual(packet["legs"][0]["captured"], 4500000)

    def test_FIN_05(self):
        packet = view(P, replace(P, ref="p2", key="second"))
        self.assertIn("possible_duplicate_charge", codes(packet))
        self.assertEqual(packet["legs"][0]["captured"], 9000000)
        self.assertTrue({"P", "p2"} <= set(refs(packet)))

    def test_FIN_06(self):
        packet = view(e("a", "authorization", 100000, state="expired"))
        self.assertEqual(packet["authorizations"]["a"]["unused"], 0)
        self.assertEqual(sum(x["captured"] for x in packet["legs"]), 0)

    def test_FIN_07(self):
        packet = view(
            e("a", "authorization", 100000, day=1),
            e("p", "capture", 40000, "a"),
            e("q", "capture", 40000, "a"),
        )
        self.assertEqual(packet["authorizations"]["a"]["unused"], 20000)
        self.assertEqual(packet["legs"][0]["captured"], 80000)

    def test_FIN_08(self):
        packet = view(P, R, e("cb", "chargeback", 2000000, "P"))
        self.assertIn("open_overlap", codes(packet))
        self.assertEqual(packet["legs"][0]["open_chargeback"], 2000000)
        self.assertEqual(packet["legs"][0]["unrefunded"], 3500000)

    def test_FIN_09(self):
        events = (
            P,
            replace(R, state="pending"),
            replace(R, ref="settled", recorded=jan(9), sequence=9),
        )
        before = view(*events)
        self.assertEqual(view(*events, day=10)["legs"][0]["unrefunded"], 3500000)
        self.assertEqual(before["legs"][0]["unrefunded"], 4500000)

    def test_FIN_10(self):
        packet = view(replace(P, currency="USD"), R)
        self.assertIn("conversion_required", codes(packet))
        self.assertEqual(packet["unmatched"][0]["currency"], "INR")
        self.assertEqual(packet["legs"][0]["currency"], "USD")
        self.assertIsNone(packet["legs"][0]["unrefunded"])

    def test_FIN_11(self):
        packet = view(
            P,
            e("w", "capture", 200000, leg="wallet"),
            R,
            e("rw", "refund", 100000, "w", leg="wallet"),
        )
        self.assertEqual(
            [(x["leg"], x["unrefunded"]) for x in packet["legs"]],
            [("card", 3500000), ("wallet", 100000)],
        )

    def test_FIN_12(self):
        packet = view(BASKET, e("d", "dispute", parent="P", line="case"))
        self.assertEqual(packet["disputes"][0]["line"], "case")
        self.assertEqual(packet["lines"][0]["captured"], 500000)
        self.assertEqual(packet["legs"][0]["captured"], 4500000)

    def test_FIN_13(self):
        cap = replace(P, parts=(Part("phone", 4500000, 3),))
        packet = view(
            cap,
            e("a", "return", line="phone", quantity=2, state="received"),
            e("b", "return", line="phone", state="pending"),
            replace(R, parts=(Part("phone", 1000000, 2),)),
        )
        self.assertEqual(packet["lines"][0]["refunded"], 1000000)
        self.assertEqual(
            [(r["quantity"], r["state"]) for r in packet["returns"]],
            [(2, "received"), (1, "pending")],
        )

    def test_FIN_14(self):
        self.assertEqual(view(e("promo", "promotion"))["legs"][0]["unrefunded"], 0)

    def test_FIN_15(self):
        packet = view(P, replace(R, amount=4500001))
        self.assertEqual(packet["issues"][0]["excess"], 1)
        self.assertIsNone(packet["legs"][0]["unrefunded"])

    def test_FIN_16(self):
        packet = view(
            P,
            e("a", "dispute", parent="P", line="phone"),
            e("b", "dispute", parent="P", line="phone"),
        )
        self.assertIn("possible_duplicate_dispute", codes(packet))
        self.assertEqual([d["id"] for d in packet["disputes"]], ["a", "b"])

    def test_FIN_17(self):
        packet = view(
            P,
            e("d", "dispute", parent="P", line="phone"),
            e("x", "close", parent="d", day=3, reason="reviewed"),
            e("r", "reopen", parent="x", day=4),
        )
        self.assertEqual(packet["disputes"][-1]["prior"], "x")
        self.assertEqual(packet["disputes"][1]["reason"], "reviewed")

    def test_FIN_18(self):
        packet = view(
            e("r", "renewal", day=5, parent="m"),
            e("m", "mandate", day=1),
            e("c", "cancel", parent="m", day=4),
        )
        self.assertEqual(refs(packet)[:3], ["m", "c", "r"])

    def test_FIN_19(self):
        packet = view(e("c", "cancel", parent="o"), e("s", "shipment", parent="o", day=3))
        self.assertIn("fulfillment_evidence_required", codes(packet))
        self.assertEqual(refs(packet)[:2], ["c", "s"])

    def test_FIN_20(self):
        packet = view(P, replace(P, source="other", state="failed"))
        self.assertIn("processor_disagreement", codes(packet))
        self.assertEqual({row["source"] for row in packet["timeline"]}, {"ledger", "other"})
        self.assertIsNone(packet["legs"][0]["unrefunded"])

    def test_FIN_21(self):
        packet = view(
            P,
            replace(R, state="pending"),
            replace(R, ref="F", state="failed", reason="decline", recorded=jan(4), sequence=4),
        )
        self.assertEqual(packet["legs"][0]["refunded"], 0)
        self.assertIn("decline", [x["reason"] for x in packet["timeline"]])

    def test_FIN_22(self):
        packet = view(
            P, replace(R, request="request"), replace(R, ref="copy", key="other", request="request")
        )
        self.assertEqual(packet["request_count"], 1)
        self.assertEqual(packet["legs"][0]["refunded"], 1000000)

    def test_FIN_23(self):
        packet = view(P, replace(P, amount=1, sequence=7))
        self.assertEqual(packet["quarantine"], [(P.identity, "event_key_collision")])
        self.assertEqual(packet["legs"][0]["captured"], 4500000)

    def test_FIN_24(self):
        packet = view(e("a", "authorization", 15, day=1), e("c", "capture", 20, "a"))
        self.assertIn("authorization_exceeded", codes(packet))
        self.assertEqual(packet["legs"][0]["captured"], 20)

    def test_FIN_25(self):
        packet = view(R)
        self.assertEqual(packet["legs"], [])
        self.assertEqual(packet["unmatched"][0]["parent"], "P")

    def test_FIN_26(self):
        packet = view(P, replace(R, amount=50000), e("v", "refund_reversal", 20000, "R", 3))
        self.assertEqual(packet["legs"][0]["refunded"], 30000)

    def test_FIN_27(self):
        packet = view(P, R, e("v", "refund_reversal", 1000001, "R", 3))
        self.assertIn("excess_reversal", codes(packet))
        self.assertIsNone(packet["legs"][0]["unrefunded"])

    def test_FIN_28(self):
        credit = e("cb", "chargeback", 1000000, "P", state="credited")
        packet = view(P, R, credit, replace(credit, ref="second"))
        self.assertEqual(packet["legs"][0]["final_credit"], 1000000)
        self.assertIn("credit_overlap", codes(packet))
        self.assertEqual(packet["legs"][0]["unrefunded"], 3500000)

    def test_FIN_29(self):
        leg = view(P, e("fee", "fee", 400))["legs"][0]
        self.assertEqual((leg["fees"], leg["captured"]), (400, 4500000))

    def test_FIN_30(self):
        parts = split(100, ["b", "c", "a"])
        self.assertEqual(parts, (Part("a", 34), Part("b", 33), Part("c", 33)))
        self.assertEqual(
            sum(x["captured"] for x in view(replace(P, amount=100, parts=parts))["lines"]), 100
        )

    def test_FIN_31(self):
        leg = view(replace(P, currency="JPY", amount=512))["legs"][0]
        self.assertEqual(display(leg["captured"], leg["currency"]), "JPY 512")

    def test_FIN_32(self):
        rate = Rate("INR", "82.505", "fx-provider", jan(1), "half_up")
        packet = view(P, replace(R, currency="USD", amount=101, rate=rate))
        fx = packet["conversions"][0]
        self.assertEqual(
            (fx["original"], fx["converted"], fx["source"]), (101, 8333, "fx-provider")
        )
        self.assertEqual(packet["legs"][0]["refunded"], 8333)

    def test_FIN_33(self):
        credit = replace(R, leg="wallet")
        self.assertIn("transfer_link_required", codes(view(P, credit)))
        packet = view(P, credit, e("t", "transfer", parent="R", state="verified"))
        self.assertEqual(packet["legs"][0]["refunded"], 1000000)

    def test_FIN_34(self):
        packet = view(P, R, e("v", "capture_reversal", 4500000, "P"))
        self.assertIn("incompatible_state", codes(packet))
        self.assertIsNone(packet["legs"][0]["unrefunded"])

    def test_FIN_35(self):
        packet = view(replace(P, amount=-10))
        self.assertEqual(packet["quarantine"], [(P.identity, "invalid_amount")])
        self.assertEqual(packet["legs"], [])

    def test_MIX_02(self):
        packet = mixed_packet()
        self.assertEqual(packet["disposition"], "escalate")
        leg = packet["legs"][0]
        self.assertEqual(
            (leg["unrefunded"], leg["pending"], leg["open_chargeback"]), (3500000, 1500000, 2000000)
        )

    def test_conservation(self):
        rng = random.Random(31)
        for _ in range(200):
            amount = rng.randrange(1, 10000000)
            refund = rng.randrange(1, amount + 1)
            reversal = rng.randrange(1, refund + 1)
            lines = [str(i) for i in range(rng.randint(1, 9))]
            events = [
                replace(P, amount=amount, parts=split(amount, lines)),
                replace(R, amount=refund, parts=split(refund, lines)),
                e("v", "refund_reversal", reversal, "R", 3, parts=split(reversal, lines)),
            ]
            rng.shuffle(events)
            packet = view(*events, *events)
            self.assertEqual(
                sum(x["unrefunded"] for x in packet["lines"]), amount - refund + reversal
            )
            self.assertEqual(packet["legs"][0]["unrefunded"], amount - refund + reversal)

    def test_replacement_without_new_charge(self):
        packet = view(P, e("new", "replacement", parent="original"))
        self.assertEqual(packet["replacements"][0]["original"], "original")
        self.assertEqual(packet["legs"][0]["captured"], 4500000)

    def test_late_pending_cannot_undo_settlement(self):
        pending = replace(R, ref="notice", state="pending", recorded=jan(7), sequence=7)
        settled = replace(R, occurred=jan(3).isoformat(), recorded=jan(4), sequence=4)
        packet = view(P, pending, settled)
        self.assertEqual(packet["legs"][0]["unrefunded"], 3500000)
        self.assertEqual(packet["legs"][0]["pending"], 0)
        self.assertFalse(packet["issues"])

    def test_missing_and_outdated_coverage(self):
        from backend.ledger import report

        self.assertIsNone(report([P], GRANT, jan(8), 100)["legs"][0]["unrefunded"])
        marker = e("old", "coverage", state="complete", recorded=jan(8))
        self.assertIsNone(report([P, marker], GRANT, jan(8), 100)["legs"][0]["unrefunded"])

    def test_rounding_policy_changes_half_cent(self):
        rate = Rate("INR", "0.5", "fx-source", jan(1), "half_even")
        self.assertEqual(rate.convert(5, "USD"), 2)
        self.assertEqual(replace(rate, rounding="half_up").convert(5, "USD"), 3)
        self.assertEqual(display(12345, "KWD"), "KWD 12.345")

    def test_partial_capture_requires_item_breakdown(self):
        notice = replace(BASKET, kind="capture_notice")
        partial = e("s", "settlement", 500000, "P")
        self.assertIn("line_allocation_required", codes(view(notice, partial)))
        posted = view(notice, replace(partial, line="case"))
        self.assertEqual(posted["lines"][0]["captured"], 500000)

    def test_expired_authorization_presents_zero(self):
        packet = view(e("a", "authorization", 100000, state="expired"))
        self.assertEqual(packet["legs"][0]["unrefunded"], 0)

    def test_return_quantity_conflict(self):
        packet = view(BASKET, e("q", "return", line="phone", quantity=5, state="received"))
        self.assertIn("return_quantity_exceeded", codes(packet))
        self.assertIsNone(packet["legs"][0]["unrefunded"])

    def test_export_replay(self):
        from pathlib import Path

        from backend.replay import load_export

        example = Path(__file__).resolve().parents[1] / "examples/mix-02.jsonl"
        result = report(load_export(example), Grant("reviewer", "C-phone-02"), jan(8), 8)
        self.assertEqual(result, mixed_packet())

    def test_settlement_portions_respect_line_caps(self):
        notice = replace(BASKET, kind="capture_notice")
        part = e("first", "settlement", 350000, "P", line="case")
        packet = view(notice, part, replace(part, ref="second", key="second"))
        self.assertIn("settlement_allocation_exceeded", codes(packet))
        self.assertIsNone(packet["legs"][0]["unrefunded"])

    def test_single_line_return_overflow(self):
        packet = view(P, e("q", "return", line="phone", quantity=2, state="received"))
        self.assertIn("return_quantity_exceeded", codes(packet))

    def test_chargeback_bounds(self):
        packet = view(P, e("cb", "chargeback", P.amount + 1, "P"))
        self.assertIn("chargeback_exceeds_capture", codes(packet))
        self.assertIsNone(packet["legs"][0]["unrefunded"])
