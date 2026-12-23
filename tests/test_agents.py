"""Failure injections for bounded worker execution."""

import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import Mock

from backend.agent_tools import BoundTools, Snapshot
from backend.contradictions import merge
from backend.run_store import Journal, disagreement
from backend.workflow import DEPENDENCIES, Limits, Provider, Workflow
from tests.test_documents import doc, packet
from tests.test_finance import P, R, view
from tests.test_policy import ITEM


def sample(*artifacts, actor="worker", revision="1", items=None):
    p = packet(
        *(artifacts or [doc("Invoice A1\nTxn R INR 10000.00 settled")]),
        ledger=view(P, R),
    )
    standard = replace(ITEM, proofs=(("gift_instruction", False, "order"),))
    return Snapshot(actor, revision, p, p.graph(), (standard,) if items is None else items)


def scripted(**changes):
    provider = Provider()
    for key, value in changes.items():
        setattr(provider, key, value)
    return provider


def run(provider=None, *, load=sample, **kw):
    return Workflow(BoundTools(load), "test", provider=provider, **kw).run()


def intercept(name, fn):
    tools = BoundTools(sample)

    def transport(task, **options):
        value = tools.read(task, **options)
        return fn(value) if task == name else value

    return transport


def unavailable(data):
    raise ConnectionError("private")


class AgentCases(unittest.TestCase):
    def test_AGT_01(self):
        r = run(scripted(plan=lambda options: "plan"))
        self.assertEqual((r["usage"]["steps"], r["reasons"]), (20, ["step_limit"]))
        self.assertIsNone(r["report"])

    def test_AGT_02(self):
        r = run(scripted(plan=lambda options: "evidence"))
        self.assertEqual((r["usage"]["calls"], r["reasons"]), (1, ["unchanged_call"]))

    def test_AGT_03(self):
        provider = scripted(report=Mock())
        r = run(provider, limits=Limits(tokens=1))
        provider.report.assert_not_called()
        self.assertEqual(r["reasons"], ["token_limit"])
        self.assertIn("validated", str(r["trace"]))

    def test_AGT_04(self):
        r = run(scripted(settlement=lambda rows: []))
        self.assertEqual(r["disposition"], "escalate")
        self.assertIn("settlement_disagreement", r["reasons"])
        self.assertEqual(
            next(x["minor"] for x in r["report"]["amounts"] if x["kind"] == "refunded"), 1000000
        )

    def test_AGT_05(self):
        fn = Mock(return_value={"broken": True})
        r = run(scripted(report=fn))
        self.assertEqual(
            (fn.call_count, r["usage"]["repairs"], r["reasons"]), (2, 1, ["malformed_report"])
        )
        self.assertIsNone(r["report"])

    def test_AGT_06(self):
        model = Mock()

        def inject(data):
            data["facts"][0]["citations"] = ["fake"]
            return data

        r = run(scripted(report=model), transport=intercept("transactions", inject))
        self.assertEqual(r["reasons"], ["unsupported_transactions"])
        model.assert_not_called()

    def test_AGT_07(self):
        r = run(transport=intercept("evidence", lambda d: {**d, "scope": "other-case"}))
        self.assertEqual(r["reasons"], ["scope_error"])
        self.assertNotIn("other-case", str(r))

    def test_AGT_08(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "journal.db"
            journal = Journal(path)
            w = Workflow(BoundTools(sample), "resume", journal=journal)
            self.assertEqual(w.run(pause_after="transactions")["reasons"], ["checkpoint"])
            journal.close()
            journal = Journal(path)
            calls = []
            tools = BoundTools(sample)

            def transport(name, **options):
                calls.append(name)
                return tools.read(name, **options)

            r = Workflow(tools, "resume", journal=journal, transport=transport).run()
            journal.close()
            self.assertEqual(calls, ["graph", "policy", "detector"])
            self.assertEqual(r["execution"], "completed")

    def test_AGT_09(self):
        def forge(d, stop):
            d["citations"][0]["start"] += 1
            return d

        r = run(scripted(report=forge, critic=lambda *args: "approve"))
        self.assertIn("approved", str(r["trace"]))
        self.assertEqual(r["reasons"], ["unsupported_report"])
        self.assertIsNone(r["report"])

    def test_AGT_10(self):
        order = iter(["detector"])
        r = run(scripted(plan=lambda options: next(order, options[0])))
        self.assertEqual(r["execution"], "completed")
        self.assertIn("precondition", str(r["trace"]))

    def test_AGT_11(self):
        with ThreadPoolExecutor(2) as pool:
            outputs = list(
                pool.map(lambda _: run(load=lambda: sample(doc("Txn R INR 50"))), range(2))
            )
        findings = [x["report"]["findings"][0] for x in outputs]
        self.assertEqual(len(merge(findings)), 1)
        with self.assertRaises(ValueError):
            merge([*findings, {**findings[0], "revision": "different"}])

    def test_AGT_12(self):
        r = run(transport=intercept("policy", unavailable))
        self.assertEqual((r["execution"], r["disposition"]), ("partially_completed", "withhold"))
        self.assertEqual(r["usage"]["retries"], 2)
        self.assertIsNone(r["report"])

    def test_AGT_13(self):
        r = run(limits=Limits(context=1))
        self.assertTrue(r["report"]["citations"][0]["required"])
        self.assertGreater(r["report"]["omitted"], 0)
        self.assertIn("context_omitted", r["reasons"])

    def test_AGT_14(self):
        fn = Mock()
        r = run(scripted(cost=1, report=fn))
        self.assertEqual(r["reasons"], ["cost_limit"])
        fn.assert_not_called()

    def test_AGT_15(self):
        a = run()
        b = Workflow(
            BoundTools(sample),
            "other",
            provider=scripted(report=lambda d, stop: {**d, "emphasis": "payments"}),
        ).run()
        self.assertTrue(disagreement(a, b)["different"])
        self.assertNotEqual(a["run"], b["run"])

    def test_AGT_16(self):
        def timeout(data):
            raise TimeoutError

        r = run(transport=intercept("graph", timeout), optional_graph=True)
        self.assertEqual((r["execution"], r["coverage"]), ("completed", "reduced"))
        self.assertFalse(r["report"]["relationships"])
        self.assertIn("graph_unavailable", r["report"]["uncertainty"])

    def test_AGT_17(self):
        r = run(scripted(critic=lambda *args: "revise"))
        self.assertEqual((r["usage"]["revisions"], r["disposition"]), (1, "escalate"))
        self.assertIsNone(r["report"])

    def test_AGT_18(self):
        def omit(d, stop):
            del d["uncertainty"]
            return d

        r = run(scripted(report=omit))
        self.assertIsNone(r["report"])
        self.assertEqual(r["reasons"], ["malformed_report"])

    def test_AGT_19(self):
        late = Event()

        def cancel(d, stop):
            w.cancel()
            late.set()
            return d

        w = Workflow(BoundTools(sample), "cancel", provider=scripted(report=cancel))
        r = w.run()
        self.assertTrue(late.wait(1))
        self.assertEqual(r["execution"], "cancelled")
        self.assertEqual(w.run(), r)
        self.assertIsNone(r["report"])

    def test_AGT_20(self):
        r = run(scripted(plan=lambda _: "unknown"))
        self.assertEqual(r["usage"]["calls"], 0)
        self.assertEqual(r["reasons"], ["unknown_tool"])
        self.assertIn("attempt", r["trace"][0])

    def test_AGT_21(self):
        attempts = []

        def fail(data):
            attempts.append(True)
            if len(attempts) == 1:
                raise TimeoutError
            time.sleep(0.7)
            return data

        r = run(transport=intercept("evidence", fail), limits=Limits(seconds=0.45, reserve=0.05))
        self.assertEqual(r["reasons"], ["timeout"])
        self.assertEqual(len(attempts), 2)
        self.assertIsNone(r["report"])

    def test_AGT_22(self):
        allowed = True

        def load():
            if not allowed:
                raise PermissionError
            return sample()

        w = Workflow(BoundTools(load), "expired")
        w.run(pause_after="evidence")
        allowed = False
        self.assertEqual(w.run()["reasons"], ["access_denied"])

    def test_AGT_23(self):
        r = run(dependencies={**DEPENDENCIES, "evidence": ("detector",)})
        self.assertEqual((r["usage"]["calls"], r["reasons"]), (0, ["dependency_cycle"]))

    def test_AGT_24(self):
        r = run(load=lambda: sample(doc("")))
        self.assertEqual(r["execution"], "completed")
        self.assertEqual(r["disposition"], "request_evidence")
        self.assertIn("empty", str(r["trace"]))

    def test_AGT_25(self):
        journal = Journal()
        a = run(journal=journal)
        second = Mock()
        b = run(scripted(report=second), journal=journal)
        self.assertEqual(a, b)
        second.assert_not_called()
        journal.close()


class RecoveryCases(unittest.TestCase):
    def test_resume_after_critic_uses_verified_permutation(self):
        store = Journal()
        first = Workflow(BoundTools(sample), "draft", journal=store)
        self.assertEqual(first.run(pause_after="critic")["reasons"], ["checkpoint"])
        report = Mock()
        second = Workflow(
            BoundTools(sample), "draft", journal=store, provider=scripted(report=report)
        )
        self.assertEqual(second.run()["execution"], "completed")
        report.assert_not_called()
        store.close()

    def test_simultaneous_publication(self):
        store = Journal()
        start = Event()

        def attempt(emphasis):
            w = Workflow(
                BoundTools(sample),
                "same-run",
                journal=store,
                provider=scripted(report=lambda d, stop: {**d, "emphasis": emphasis}),
            )
            start.wait(1)
            return w.run()

        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(attempt, k) for k in ("payments", "evidence")]
            start.set()
            results = [job.result() for job in jobs]
        final = Workflow(BoundTools(sample), "same-run", journal=store).run()
        self.assertTrue(final["report"])
        self.assertTrue(all(r == final or r["reasons"] == ["concurrent_attempt"] for r in results))
        store.close()

    def test_inconclusive_success_and_clean_control(self):
        r = run(load=lambda: sample(items=(ITEM,)))
        self.assertEqual((r["execution"], r["disposition"]), ("completed", "escalate"))
        self.assertIn("proof:gift_instruction", r["report"]["uncertainty"])
        self.assertEqual(run()["disposition"], "ready_for_human_review")

    def test_invalid_ledger_citation_is_blocked_even_on_approval(self):
        def corrupted():
            s = sample()
            s.packet.ledger["legs"][0]["citations"] = [("ledger", "main", "fake")]
            return s

        r = run(load=corrupted)
        self.assertIsNone(r["report"])
        self.assertEqual(r["reasons"], ["inconsistent_ledger"])

    def test_retry_on_first_malformed_response(self):
        seen = []

        def repair(d, stop):
            seen.append(True)
            return {} if len(seen) == 1 else d

        r = run(scripted(report=repair))
        self.assertEqual((r["execution"], r["usage"]["repairs"]), ("completed", 1))

    def test_unavailable_store(self):
        journal = Journal()
        journal.close()
        r = run(journal=journal)
        self.assertEqual(r["reasons"], ["checkpoint_unavailable"])
        self.assertIsNone(r["report"])

    def test_checkpoint_incompatible_configuration(self):
        journal = Journal()
        w = Workflow(BoundTools(sample), "case", journal=journal)
        w.run(pause_after="evidence")
        changed = Workflow(BoundTools(sample), "case", journal=journal, limits=Limits(context=1))
        self.assertEqual(changed.run()["reasons"], ["access_denied"])
        journal.close()

    def test_expired_cost_and_call_reservations(self):
        r = run(limits=Limits(calls=1))
        self.assertEqual(r["reasons"], ["call_limit"])
        self.assertEqual(r["usage"]["calls"], 1)
        self.assertEqual(
            run(scripted(cost=1), limits=Limits(cost=2))["reasons"], ["external_disabled"]
        )
