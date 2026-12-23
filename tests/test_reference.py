"""Hand-reviewed expectations. Do not derive expected outputs from simulator data."""

import json
import unittest

from simulator.__main__ import demo


class ReferenceTests(unittest.TestCase):
    def test_MIX_01(self):
        (packet,) = demo("MIX-01")["packets"]
        self.assertEqual(
            packet["balance"],
            {
                "currency": "INR",
                "captured_minor": 4_500_000,
                "refunded_minor": 1_000_000,
                "unrefunded_minor": 3_500_000,
                "citations": ("P1", "R1", "H8"),
            },
        )
        self.assertEqual(packet["disposition"], "escalate")
        self.assertEqual(packet["requests"], ["destination_authorization", "issuer_confirmation"])
        self.assertEqual(
            packet["findings"],
            [
                {"code": "destination_mismatch", "citations": ["O1", "S1"]},
                {"code": "merchant_claim", "citations": ["M1"]},
                {"code": "invoice_reuse_signal", "citations": ["I1", "L1"]},
            ],
        )
        self.assertNotIn("fraud", json.dumps(packet))

    def test_MIX_03(self):
        result = demo("MIX-03")
        before, after = result["packets"]
        self.assertEqual(before["requests"], ["delivery_evidence"])
        self.assertEqual(before["findings"], [])
        self.assertNotIn("S1", json.dumps(before))
        self.assertNotIn("delivery_scan", json.dumps(before))
        (scan,) = [row for row in after["timeline"] if row["ref"] == "S1"]
        self.assertEqual(scan["occurred"], "2026-01-05T00:00:00+00:00")
        self.assertEqual(scan["recorded"], "2026-01-10T00:00:00+00:00")
        self.assertEqual(after["requests"], ["recipient_proof"])
        self.assertEqual(after["findings"], [{"code": "scan_only", "citations": ["S1"]}])
        for packet in before, after:
            self.assertEqual(packet["disposition"], "request_evidence")
            self.assertEqual(packet["balance"]["unrefunded_minor"], 4_500_000)
        revision = result["revision"]
        self.assertEqual(revision["new_sources"], ["S1", "H10"])
        self.assertEqual(revision["previous_input"], before["manifest"]["input_digest"])
        self.assertEqual(revision["current_input"], after["manifest"]["input_digest"])
        self.assertNotEqual(revision["previous_input"], revision["current_input"])

    def test_MIX_45(self):
        (packet,) = demo("MIX-45")["packets"]
        self.assertEqual(packet["balance"]["unrefunded_minor"], 4_500_000)
        self.assertEqual(packet["balance"]["refunded_minor"], 0)
        self.assertEqual(packet["requests"], [])
        self.assertEqual(packet["disposition"], "ready_for_human_review")
        self.assertEqual(
            packet["findings"],
            [
                {"code": "verified_receipt", "citations": ["O1", "S1", "V1"]},
            ],
        )
        self.assertNotIn("action", packet)

    def test_evidence_and_policy(self):
        for scenario in ("MIX-01", "MIX-03", "MIX-45"):
            for packet in demo(scenario)["packets"]:
                self.assertEqual(packet["execution"], "completed")
                self.assertEqual(packet["policy"], "IN-GOODS-V1")
                self.assertNotIn("received_by_buyer", json.dumps(packet))
                self.assertNotIn(scenario, json.dumps(packet))
                refs = {row["ref"] for row in packet["timeline"]}
                for item in [packet["balance"], *packet["findings"]]:
                    self.assertTrue(item["citations"])
                    self.assertTrue(set(item["citations"]) <= refs)
