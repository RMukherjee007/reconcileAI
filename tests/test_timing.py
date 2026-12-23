"""Time contracts use two independent visibility clocks, UTC and local civil time."""

import json
import random
import unittest
from dataclasses import replace
from datetime import timedelta

from backend.history import history
from backend.ledger import changes, report
from simulator.reference import jan
from tests.test_finance import GRANT, P, R, e, refs, view


def at(*events, day=8, mark=100):
    return history(events, GRANT, jan(day), mark)


class TemporalCases(unittest.TestCase):
    def test_TIM_01(self):
        captured = e("notice", "capture_notice", 2000, day=2, recorded=jan(6), sequence=6)
        settled = e("S", "settlement", 2000, "notice", 3)
        before = view(settled, captured, day=4)
        self.assertEqual(before["unmatched"][0]["ref"], settled.identity)
        self.assertFalse(before["legs"])
        self.assertEqual(view(captured, settled, settled)["legs"][0]["unrefunded"], 2000)

    def test_TIM_02(self):
        a = e("a", "scan", occurred="2026-01-01T05:30:00+05:30")
        b = e("b", "scan", occurred="2025-12-31T19:00:00-05:00")
        rows = at(a, b).audit["timeline"]
        self.assertEqual(rows[0]["utc"], rows[1]["utc"])
        self.assertEqual({r["occurred"] for r in rows}, {a.occurred, b.occurred})

    def test_TIM_03(self):
        a = e("a", "scan", occurred=None)
        self.assertEqual(at(a, P).order(a, P), "uncertain")
        self.assertTrue(at(a).audit["timeline"][0]["order_uncertain"])

    def test_TIM_04(self):
        a = e("a", "scan", source="device", occurred=jan(5).isoformat())
        b = e("b", "scan", source="carrier")
        snap = at(a, b)
        self.assertIn((a.identity, "clock_skew"), snap.audit["warnings"])
        self.assertEqual(snap.order(a, b), "uncertain")

    def test_TIM_05(self):
        a = e("a", "cancel")
        b = e("b", "shipment")
        self.assertEqual(at(a, b).order(a, b), "tie")
        self.assertEqual(at(a, b).audit["ties"], [[a.identity, b.identity]])
        self.assertFalse(view(a, b)["issues"])

    def test_TIM_06(self):
        packet = view(e("d", "document", parent="o"), e("o", "order", day=3))
        self.assertEqual(packet["issues"][0]["reason"], "possible_backdating")
        self.assertEqual(refs(packet)[:2], ["d", "o"])

    def test_TIM_07(self):
        payment = replace(P, recorded=jan(7))
        self.assertEqual(view(payment, day=6)["legs"], [])
        self.assertEqual(view(payment)["legs"][0]["captured"], 4500000)

    def test_TIM_08(self):
        scan = e("s", "delivery", day=5, recorded=jan(10))
        self.assertFalse(at(scan).active)
        self.assertEqual(at(scan, day=10).active, (scan,))

    def test_TIM_09(self):
        a = e("a", "delivery", day=3)
        b = e("b", "delivery", key="a", day=4, previous="a", recorded=jan(9))
        self.assertEqual(at(a, b).active, (a,))
        later = at(a, b, day=10)
        self.assertEqual(later.active, (b,))
        self.assertEqual(later.audit["revisions"][0]["from"], a.identity)

    def test_TIM_10(self):
        first = e("v1", "policy")
        later = e("v2", "policy", key="v1", day=4, previous="v1")
        original = view(first, later, mark=3)
        self.assertEqual(refs(original), ["v1"])
        self.assertTrue(changes(original, view(first, later))["policy_changed"])
        self.assertEqual(refs(original), ["v1"])

    def test_TIM_11(self):
        close = e("x", "close", parent="d", day=4)
        other = e("new", "evidence", day=6)
        events = [P, e("d", "dispute", parent="P", line="phone"), close]
        early = view(*events, day=5)
        self.assertIn(other.identity, changes(early, view(*events, other))["new_sources"])
        self.assertEqual(early, view(*events, other, day=5))

    def test_TIM_12(self):
        late = jan(10) + timedelta(days=100)
        resume = e(
            "new", "reopen", parent="x", recorded=late, occurred=late.isoformat(), sequence=10
        )
        events = [
            e("d", "dispute", parent="P", line="phone"),
            e("x", "close", parent="d", day=3),
            resume,
        ]
        a, b = report(events, GRANT, jan(8), 9), report(events, GRANT, late, 10)
        self.assertEqual(changes(a, b)["cutoffs"], [jan(8).isoformat(), late.isoformat()])
        self.assertEqual(b["disputes"][-1]["prior"], "x")
        self.assertNotIn("new", refs(a))

    def test_TIM_13(self):
        neighbor = e("later", "relationship", key="neighbor", parent="P", day=10)
        self.assertEqual(view(P, neighbor), view(P))
        self.assertNotIn("neighbor", json.dumps(view(P, neighbor)))
        self.assertEqual(view(P, neighbor, day=10)["relations"], ["neighbor"])
        self.assertFalse(
            history([neighbor], replace(GRANT, allow_overlap=False), jan(10), 100).active
        )

    def test_TIM_14(self):
        event = e("a", "scan", occurred="2025-11-02T01:30", zone="America/New_York")
        self.assertEqual(
            at(event).audit["quarantine"], [(event.identity, "ambiguous_offset_required")]
        )
        self.assertTrue(at(replace(event, occurred="2025-11-02T01:30-05:00")).active)

    def test_TIM_15(self):
        event = e("a", "scan", occurred="2025-03-09T02:15", zone="America/New_York")
        self.assertEqual(
            at(event).audit["quarantine"], [(event.identity, "nonexistent_local_time")]
        )

    def test_TIM_16(self):
        day = e("a", "document", occurred="2026-01-01", zone="Asia/Kolkata")
        scan = e("b", "scan", occurred="2026-01-01T17:00+05:30", precision="minute")
        self.assertEqual(at(day, scan).order(day, scan), "uncertain")
        self.assertEqual(at(day, scan).audit["timeline"][1]["precision"], "minute")

    def test_TIM_17(self):
        a = e("a", "scan", sequence=1)
        b = replace(a, ref="b", previous="a", sequence=2)
        c = replace(a, ref="c", previous="b", sequence=3)
        self.assertEqual(at(c, a, b, mark=2).active, (b,))
        self.assertEqual(at(c, b, a).active, (c,))

    def test_TIM_18(self):
        scan = e("a", "scan", day=8, sequence=10)
        self.assertFalse(at(scan, mark=9).active)
        self.assertEqual(at(scan, mark=10).active, (scan,))

    def test_TIM_19(self):
        change = replace(P, ref="correct", previous="P", amount=500, sequence=2, recorded=jan(2))
        withdrawn = replace(
            change, ref="withdraw", previous="correct", withdrawn=True, sequence=3, recorded=jan(3)
        )
        events = P, change, withdrawn
        self.assertEqual(at(*events, mark=1).active, (P,))
        self.assertEqual(at(*events, mark=2).active, (change,))
        self.assertEqual(at(*events).active, ())
        self.assertTrue(at(*events).audit["revisions"][-1]["withdrawn"])

    def test_TIM_20(self):
        future = e("f", "scheduled", occurred=jan(20).isoformat())
        packet = view(future)
        self.assertNotIn("f", refs(packet))
        self.assertEqual(packet["scheduled"][0]["ref"], "f")

    def test_TIM_21(self):
        future = replace(P, occurred=jan(20).isoformat())
        packet = view(future)
        self.assertEqual(packet["quarantine"], [(P.identity, "future_completion")])
        self.assertEqual(packet["legs"], [])

    def test_TIM_22(self):
        a = e("a", "scan", occurred="2026-01-01T23:30+05:30")
        b = e("b", "scan", occurred="2026-01-01T14:00-05:00")
        india = report([b, a], GRANT, jan(8), 50, "Asia/Kolkata")
        self.assertEqual(india["days"], {"2026-01-01": ["a"], "2026-01-02": ["b"]})
        self.assertEqual(refs(india), ["a", "b"])
        self.assertEqual(at(a, b).audit["days"], {"2026-01-01": ["a", "b"]})

    def test_TIM_23(self):
        events = [
            P,
            R,
            replace(R, ref="fixed", amount=300, previous="R", sequence=4, recorded=jan(5)),
            P,
            e("f", "fee", 100),
            e("a", "document"),
            e("future", "delivery", day=9),
        ]
        expected = view(*events)
        self.assertEqual(expected["legs"][0]["unrefunded"], 4499700)
        rng = random.Random(127)
        for _ in range(100):
            rng.shuffle(events)
            self.assertEqual(view(*events), expected)

    def test_TIM_24(self):
        packet = view(replace(P, trusted_recording=False))
        self.assertEqual(packet["untrusted_count"], 1)
        self.assertNotIn("P", refs(packet))
        self.assertEqual(packet["disposition"], "withhold")

    def test_TIM_25(self):
        a = e("a", "scan", day=4, position=1)
        b = e("b", "scan", day=2, position=2)
        snap = at(a, b)
        self.assertIn((b.identity, "source_order_conflict"), snap.audit["warnings"])
        self.assertEqual(snap.order(a, b), "uncertain")
