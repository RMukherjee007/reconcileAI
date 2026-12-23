"""POL-01 to POL-20. Independently expected eligibility, decisions and citations."""

import unittest
from dataclasses import replace
from datetime import datetime

from backend.policy import LIBRARY, Clause, Item, decide, rank, resolve
from simulator.reference import jan

BASE = Clause(
    "standard",
    1,
    "Collect the recipient's signature.",
    "purchase",
    jan(1),
    jan(1),
    "delivery",
    "signature",
)
ITEM = Item("phone", jan(2), jan(8), "IN", "order-1", purchase_ref="order-1", filing_ref="claim-1")


def choose(*clauses, item=ITEM):
    return decide(clauses, item, jan(10))


class PolicyCases(unittest.TestCase):
    def test_POL_01(self):
        ledger = replace(
            BASE, key="history", text="Obtain ledger history.", topic="money", effect="ledger"
        )
        r = choose(BASE, ledger)
        self.assertEqual(r["requirements"], {"delivery": "signature", "money": "ledger"})
        self.assertEqual(set(r["applied"]), {"standard@1", "history@1"})
        self.assertEqual(r["clauses"]["history@1"]["text"], ledger.text)

    def test_POL_02(self):
        r = choose(BASE, replace(BASE, key="counter", effect="waive", text="Waive the signature."))
        self.assertIn("conflict:delivery", r["requests"])
        self.assertFalse(r["requirements"])
        self.assertEqual(len(r["clauses"]), 2)

    def test_POL_03(self):
        r = choose(replace(BASE, end=jan(2)))
        self.assertEqual(r["requests"], ["applicable_policy"])
        self.assertEqual(r["excluded"][0]["field"], "effective_interval")

    def test_POL_04(self):
        special = replace(
            BASE,
            key="exception",
            overrides=BASE.key,
            effect="alternate",
            text="Accept authorized alternate.",
        )
        r = choose(BASE, special)
        self.assertEqual(r["overrides"], {"standard@1": ["exception@1"]})
        self.assertEqual(set(r["clauses"]), {"standard@1", "exception@1"})
        self.assertEqual(r["requirements"], {"delivery": "alternate"})

    def test_POL_05(self):
        r = choose(BASE, replace(BASE, region="CA", key="canada"))
        self.assertEqual(r["applied"], ["standard@1"])
        self.assertEqual(r["basis"]["region_ref"], "order-1")
        self.assertNotIn("canada@1", r["clauses"])

    def test_POL_06(self):
        r = decide(LIBRARY, replace(ITEM, product="digital"), jan(8))
        self.assertEqual(r["requirements"], {"delivery": "download_receipt"})

    def test_POL_07(self):
        offer = replace(BASE, key="store", merchant="A", effect="registered", overrides=BASE.key)
        self.assertEqual(choose(BASE, offer)["applied"], ["standard@1"])
        item = replace(ITEM, merchant="A")
        self.assertIn("merchant_contract", choose(BASE, offer, item=item)["requests"])
        signed = replace(item, contract_ref="contract-A")
        self.assertEqual(
            choose(BASE, offer, item=signed)["requirements"], {"delivery": "registered"}
        )
        self.assertFalse(choose(BASE, replace(offer, overrides=""), item=signed)["applied"])

    def test_POL_08(self):
        old = replace(BASE, end=jan(5))
        new = replace(BASE, version=2, start=jan(5))
        clauses = [
            old,
            new,
            *[replace(c, key="file", topic="filing", trigger="filing") for c in (old, new)],
        ]
        r = choose(*clauses)
        self.assertEqual(set(r["applied"]), {"standard@1", "file@2"})
        self.assertEqual(r["basis"]["triggers"]["filing"], jan(8).isoformat())

    def test_POL_09(self):
        r = choose()
        self.assertEqual(r["status"], "unresolved")
        self.assertIn("applicable_policy", r["requests"])
        self.assertFalse(r["requirements"])

    def test_POL_10(self):
        r = choose(replace(BASE, ambiguous=True, text="Occasionally accept signatures."))
        self.assertIn("interpret:standard@1", r["requests"])
        self.assertEqual(r["clauses"]["standard@1"]["text"], "Occasionally accept signatures.")
        self.assertFalse(r["applied"])

    def test_POL_11(self):
        r = resolve([BASE], [ITEM, replace(ITEM, line="download", product="digital")], jan(10))
        self.assertEqual(
            [r[k]["status"] for k in ("phone", "download")], ["resolved", "unresolved"]
        )

    def test_POL_12(self):
        trial = replace(BASE, key="trial", days=2, trigger="filing", category="return")
        self.assertEqual(
            choose(replace(BASE, days=7), trial)["deadlines"]["standard@1"]["due"],
            jan(9).isoformat(),
        )
        r = choose(BASE, trial, item=replace(ITEM, category="return"))
        self.assertEqual(r["deadlines"]["trial@1"]["due"], jan(10).isoformat())

    def test_POL_13(self):
        class Encoder:
            def encode(self, texts):
                self.inputs = texts
                return [[1.0, 0.0] for _ in texts]

        model = Encoder()
        r = choose(
            BASE, replace(BASE, key="other", region="US", text="exact search match", priority=999)
        )
        self.assertEqual(rank(r, "exact search match", model), [("standard@1", 1.0)])
        self.assertEqual(model.inputs, ["exact search match", BASE.text])
        self.assertEqual(r["excluded"], [{"ref": "other@1", "field": "region"}])

    def test_POL_14(self):
        r = choose(replace(BASE, end=jan(2)), replace(BASE, start=jan(2), version=2))
        self.assertEqual(r["applied"], ["standard@2"])

    def test_POL_15(self):
        future = replace(BASE, recorded=jan(11), key="future", priority=100)
        self.assertEqual(choose(BASE, future), choose(BASE))

    def test_POL_16(self):
        r = choose(replace(BASE, region=""), item=replace(ITEM, region="", region_ref=""))
        self.assertFalse(r["applied"])
        self.assertIn("region", r["requests"])

    def test_POL_17(self):
        r = decide(LIBRARY, ITEM, jan(10))
        self.assertEqual(r["requests"], ["proof:gift_instruction"])
        self.assertFalse(r["applied"])
        for confirmed, expected in [(False, "verified_recipient"), (True, "authorized_recipient")]:
            item = replace(ITEM, proofs=(("gift_instruction", confirmed, "review-9"),))
            self.assertEqual(decide(LIBRARY, item, jan(10))["requirements"]["delivery"], expected)

    def test_POL_18(self):
        for inclusive in (True, False):
            c = replace(BASE, days=6, zone="Asia/Kolkata", inclusive=inclusive)
            stamp = choose(c)["deadlines"]["standard@1"]
            self.assertEqual(stamp["due"], "2026-01-08T05:30:00+05:30")
            self.assertIs(stamp["timely"], inclusive)

    def test_POL_19(self):
        for version in (1, 2):
            r = choose(BASE, replace(BASE, version=version, start=jan(2)))
            self.assertIn("overlapping_versions:standard", r["requests"])
            self.assertFalse(r["applied"])

    def test_POL_20(self):
        c = replace(BASE, references=("exclusion",))
        self.assertIn("linked_clause:exclusion", choose(c)["requests"])
        linked = replace(
            BASE, key="exclusion", topic="restrictions", text="Never infer delivery from silence."
        )
        r = choose(c, linked)
        self.assertEqual(r["status"], "resolved")
        self.assertEqual(r["clauses"]["exclusion@1"]["text"], linked.text)

    def test_daylight_saving_and_unknown_trigger(self):
        self.assertFalse(choose(replace(BASE, trigger="unknown"))["applied"])
        clock = datetime.fromisoformat
        item = replace(
            ITEM,
            purchase=clock("2026-03-07T12:00:00-05:00"),
            filing=clock("2026-03-08T12:00:00-04:00"),
        )
        r = decide(
            [replace(BASE, days=1, zone="America/New_York")],
            item,
            clock("2026-03-09T12:00:00-04:00"),
        )
        self.assertEqual(r["deadlines"]["standard@1"]["due"], item.filing.isoformat())
