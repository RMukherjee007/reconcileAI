import json
import subprocess
import sys
import unittest
from dataclasses import replace

from backend.runtime import run
from backend.temporal import Grant
from simulator.reference import generate, jan, render


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.world = generate("MIX-01")
        self.rows = render(self.world)
        self.grant = Grant("reviewer", self.world.case_id, allow_overlap=True)
        self.refund = next(row for row in self.rows if row.ref == "R1")

    def packet(self, rows, **options):
        return run(
            rows,
            self.world.case_id,
            jan(8),
            options.get("watermark", 100),
            options.get("grant", self.grant),
        )

    def test_reproduction(self):
        self.assertEqual(self.rows, render(generate("MIX-01", 42)))
        self.assertNotEqual(self.rows, render(generate("MIX-01", 43)))
        self.assertEqual(self.packet(self.rows), self.packet(tuple(reversed(self.rows))))

    def test_hidden_outcome_cannot_control_packet(self):
        changed = replace(self.world, received_by_buyer=True)
        self.assertEqual(self.packet(self.rows), self.packet(render(changed)))

    def test_runtime_imports_no_offline_code(self):
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, backend.runtime; "
                "assert {'simulator','evaluation','tests'}.isdisjoint(sys.modules)",
            ],
            check=True,
        )

    def test_revoked_wrong_case_and_offline_roles(self):
        for grant in (
            replace(self.grant, case_id="foreign"),
            replace(self.grant, revoked=True),
            Grant("evaluator", self.world.case_id),
            Grant("ingestion", self.world.case_id),
        ):
            with self.assertRaises(PermissionError):
                self.packet(self.rows, grant=grant)

    def test_other_case_and_future_record_do_not_change_packet(self):
        intruder = replace(self.refund, case_id="other", amount_minor=300)
        late = replace(self.refund, recorded=jan(10), amount_minor=100)
        self.assertEqual(self.packet(self.rows), self.packet(self.rows + (intruder, late)))

    def test_replay_after_late_scan(self):
        world = generate("MIX-03")
        rows = render(world)
        grant = Grant("reviewer", world.case_id)
        early = tuple(row for row in rows if row.recorded <= jan(8))
        mark = max(row.sequence for row in early)
        first = run(early, world.case_id, jan(8), mark, grant)
        run(rows, world.case_id, jan(10), len(rows), grant)
        self.assertEqual(first, run(rows, world.case_id, jan(8), mark, grant))
        self.assertEqual(
            first, run(rows, world.case_id, jan(8), len(rows), grant) | {"watermark": mark}
        )

    def test_watermark_at_cutoff(self):
        mark = next(r.sequence for r in self.rows if r.ref == "H8")
        self.assertIsNone(self.packet(self.rows, watermark=mark - 1)["balance"])
        self.assertIsNotNone(self.packet(self.rows, watermark=mark)["balance"])

    def test_reuse_signal_requires_permission(self):
        packet = self.packet(self.rows, grant=replace(self.grant, allow_overlap=False))
        self.assertNotIn("L1", json.dumps(packet))
        self.assertNotIn("issuer_confirmation", packet["requests"])

    def test_refund_retries_and_second_notification(self):
        notice = replace(self.refund, ref="R2", sequence=12)
        result = self.packet(self.rows + (self.refund, notice))
        self.assertEqual(result["balance"]["refunded_minor"], 1_000_000)

    def test_second_distinct_refund(self):
        other = replace(self.refund, ref="R2", value="refund-2", sequence=12)
        result = self.packet(self.rows + (other,))
        self.assertEqual(result["balance"]["refunded_minor"], 2_000_000)

    def test_unresolved_money(self):
        for changes, reason in [
            ({"parent": "unlinked", "value": "second"}, "unmatched_refund"),
            ({"amount_minor": 4_000_000, "value": "second"}, "excess_refund"),
            ({"amount_minor": 100}, "posting_collision"),
        ]:
            other = replace(self.refund, ref="another", **changes)
            packet = self.packet(self.rows + (other,))
            self.assertIsNone(packet["balance"])
            self.assertIn(reason, packet["requests"])

    def test_no_false_zero_or_receipt(self):
        world = generate("MIX-45")
        for ref, reason in (
            ("H8", "complete_payment_and_refund_history"),
            ("V1", "recipient_proof"),
            ("C1", "customer_complaint"),
        ):
            rows = tuple(row for row in render(world) if row.ref != ref)
            packet = run(rows, world.case_id, jan(8), 100, Grant("reviewer", world.case_id))
            self.assertEqual(packet["disposition"], "request_evidence")
            self.assertIn(reason, packet["requests"])
            if ref == "H8":
                self.assertIsNone(packet["balance"])

    def test_bad_source_and_collision_rejected(self):
        for changes in ({"source": "merchant"}, {"amount_minor": 1}, {"currency": "USD"}):
            with self.assertRaises(ValueError):
                self.packet(self.rows + (replace(self.refund, **changes),))

    def test_incomplete_coverage_marker_withholds_balance(self):
        rows = tuple(replace(row, value="partial") if row.ref == "H8" else row for row in self.rows)
        self.assertIsNone(self.packet(rows)["balance"])

    def test_only_aggregate_overlap_signal(self):
        rows = tuple(
            replace(row, value="foreign-account") if row.ref == "L1" else row for row in self.rows
        )
        with self.assertRaises(ValueError):
            self.packet(rows)

    def test_premature_receipt_does_not_count(self):
        world = generate("MIX-45")
        rows = tuple(
            replace(row, occurred=jan(4)) if row.ref == "V1" else row for row in render(world)
        )
        packet = run(rows, world.case_id, jan(8), 100, Grant("reviewer", world.case_id))
        self.assertEqual(packet["requests"], ["recipient_proof"])

    def test_require_units_and_timezone(self):
        for amount in (0, -1, 0.01, True):
            with self.assertRaises(ValueError):
                replace(self.refund, amount_minor=amount)
        with self.assertRaises(ValueError):
            replace(self.refund, recorded=jan(8).replace(tzinfo=None))

    def test_private_text_is_omitted_but_manifest_detects_revision(self):
        def redact(marker):
            return self.packet(
                tuple(
                    replace(row, value=marker) if row.ref in ("I1", "C1", "M1") else row
                    for row in self.rows
                )
            )

        first = redact("private-canary-1")
        second = redact("private-canary-2")
        self.assertNotIn("private-canary", json.dumps(first))
        self.assertEqual(first["timeline"], second["timeline"])
        self.assertNotEqual(first["manifest"]["input_digest"], second["manifest"]["input_digest"])
