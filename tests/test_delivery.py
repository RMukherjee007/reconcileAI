"""Phase 6 service-level tests. Expected balances are independent minor-unit literals."""

import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.api import create_app
from backend.reviews import Store


def amount(result, kind="unrefunded"):
    return [a["minor"] for a in result["report"]["amounts"] if a["kind"] == kind]


def observations(result):
    return [f["reason"] for f in result["observations"]]


def auth(actor):
    return {"Authorization": "Bearer test-" + actor}


class DeliveryCases(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cases"
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        self.store = Store(self.path)
        self.client = TestClient(
            create_app(
                self.store,
                tokens={"test-" + a: a for a in ("maya", "noah", "admin", "research", "ingest")},
            )
        )

    def stop(self):
        self.client.close()
        self.store.close()

    def restart(self):
        self.stop()
        self.start()

    def request(self, i, path="", data=None, actor="maya", status=200):
        url = f"/api/cases/RA-41{i:02}" + path
        r = self.client.request(
            "GET" if data is None else "POST", url, headers=auth(actor), json=data
        )
        self.assertEqual(r.status_code, status, r.text[:300])
        return r.json()

    def investigate(self, i, key=None, version=1, replay=None, **kw):
        return self.request(
            i, "/investigations", dict(key=key or uuid4().hex, version=version, replay=replay), **kw
        )

    def result(self, i, **kw):
        return self.investigate(i, **kw)["result"]

    def change(self, i, kind="advance", **kw):
        data = dict(
            revision=self.request(i)["revision"],
            kind=kind,
            key=uuid4().hex,
            reason="New evidence",
            **kw,
        )
        return self.request(i, "/evidence", data, "ingest")

    def newer(self, i):
        return self.result(i, version=self.change(i)["version"])

    def review(self, r, action, actor="maya", status=200, reason="Checked documentation", **kw):
        return self.request(
            int(r["id"][-2:]),
            "/reviews",
            dict(run=r["latest"], revision=r["revision"], action=action, reason=reason, **kw),
            actor,
            status,
        )

    def configure(self, i, **kw):
        with self.store.edit(f"RA-41{i:02}", write=True) as d:
            d["source"].update(kw)

    def test_OPS_01(self):
        def outage():
            self.store.offline = True

        self.store.before_commit = outage
        self.investigate(1, status=503)
        self.investigate(2, status=503)
        self.store.offline = False
        self.assertIsNone(self.request(1)["latest"])
        self.assertEqual(self.request(2)["runs"], [])

    def test_OPS_02(self):
        self.result(1)
        with self.store.edit("RA-4101", write=True) as d:
            d["effects"]["graph"]["version"] = 0
        self.store.failed_target = "graph"
        self.investigate(1, status=503)
        self.store.failed_target = None
        self.result(1)
        with self.store.edit("RA-4101") as d:
            self.assertEqual(d["effects"]["graph"]["version"], 1)

    def test_OPS_03(self):
        self.result(1)
        self.store.profile["embedding"] = "new"
        self.store.failed_target = "search"
        self.investigate(1, status=503)
        self.store.failed_target = None
        self.store.recover()
        with self.store.edit("RA-4101") as d:
            self.assertEqual(d["effects"]["search"]["embedding"], "new")

    def test_OPS_04(self):
        self.configure(45, fault="vector")
        r = self.result(45)
        self.assertEqual(r["retrieval"], "keyword")
        self.assertTrue(r["report"]["citations"])

    def test_OPS_05(self):
        self.configure(45, fault="rate")
        r = self.result(45)
        self.assertEqual(r["reasons"], ["unavailable"])
        self.assertEqual([t["backoff_ms"] for t in r["trace"] if "backoff_ms" in t], [25, 50])
        self.assertIsNone(r["report"])

    def test_OPS_06(self):
        self.configure(45, fault="ocr")
        r = self.result(45)
        self.assertEqual(r["reasons"], ["processing_failed"])
        self.assertIn("ocr_failed", r["issues"])
        self.assertEqual(r["documents"][0]["status"], "extraction_failed")
        self.configure(45, fault=None)
        retry = self.result(45)
        self.assertEqual(retry["documents"][0]["content"], r["documents"][0]["content"])
        self.assertNotIn("ocr_failed", retry["reasons"])

    def test_OPS_07(self):
        paused = self.store.investigate("RA-4101", "maya", "job", 1, pause="transactions")
        self.restart()
        done = self.investigate(1, key="job")
        self.assertEqual(paused["id"], done["run"])
        self.assertEqual(len(self.request(1)["runs"]), 1)
        self.assertEqual(sum(t["stage"] == "transactions" for t in done["result"]["trace"]), 1)

    def test_OPS_08(self):
        r = self.investigate(45)
        self.review(r, "accept")
        e = self.review(r, "reject", "noah", 409)
        self.assertEqual(e["detail"]["current"]["state"], "accepted")

    def test_OPS_09(self):
        first = self.investigate(1, key="shared")
        self.assertEqual(first, self.investigate(1, key="shared"))
        self.assertNotEqual(first["run"], self.investigate(1, key="shared", actor="noah")["run"])

    def test_OPS_10(self):
        self.store.before_commit = lambda: self.change(3)
        self.assertEqual(self.investigate(3)["status"], "superseded")
        self.assertIsNone(self.request(3)["latest"])
        self.store.before_commit = None
        self.assertEqual(self.result(3, version=2)["gaps"], [])

    def test_OPS_11(self):
        first = self.investigate(23, key="old")
        self.change(23)
        self.investigate(23, key="old", version=2, status=409)
        self.request(23, "/reports/" + first["run"], status=409)
        self.assertEqual(amount(self.result(23, version=2)), [3000000])

    def test_OPS_12(self):
        first = self.investigate(45)
        self.store.profile["model"] = "new"
        new = self.investigate(45, replay=first["run"])
        self.assertFalse(new["equivalent"])
        self.assertEqual(new["previous"], first["run"])

    def test_OPS_13(self):
        self.store.failed_target = "search"
        self.change(1, "submit", body="Invoice B200")
        self.store.remove("RA-4101", "Account removal")
        self.restart()
        with self.store.edit("RA-4101", removed=True) as d:
            self.assertFalse(d["outbox"] or d["effects"] or d["source"])
        self.request(1, status=410)

    def test_OPS_14(self):
        payload = dict(kind="advance", key="repeat", revision=0, reason="Carrier correction")
        for _ in range(2):
            self.request(3, "/evidence", payload, "ingest")
        self.request(3, "/evidence", dict(payload, reason="Changed"), "ingest", 409)
        self.store.drain("RA-4103")
        with self.store.edit("RA-4103") as d:
            self.assertEqual((len(d["history"]), len(d["attempts"]), d["version"]), (1, 2, 2))

    def test_OPS_15(self):
        self.store.failed_target = "search"
        self.change(3)
        self.assertTrue(self.request(3)["projection_pending"])
        self.restart()
        with self.store.edit("RA-4103") as d:
            self.assertEqual([d["effects"][k]["version"] for k in ("graph", "search")], [2, 2])
            self.assertEqual([x["failed"] for x in d["attempts"]], [False, True, False])

    def test_REV_01(self):
        r = self.investigate(3)
        self.assertIn("delivery_confirmation", r["result"]["reasons"])
        self.review(r, "accept", status=409)

    def test_REV_02(self):
        r = self.review(
            self.investigate(11),
            "reject",
            category="identity",
            reason="Original ownership confirmed",
        )
        error = self.request(11, "/errors")[0]
        self.assertEqual(error["review"], r["revision"])
        path = "/errors/" + str(r["revision"])
        self.request(11, path, {"category": "identity"}, status=403)
        self.assertTrue(self.request(11, path, {"category": "identity"}, "noah")["adjudicated"])
        self.assertEqual(self.request(11)["history"][0]["reason"], "Original ownership confirmed")

    def paired(self, i, **meta):
        baseline = self.result(i)
        self.configure(i, **meta)
        other = self.result(i)
        self.assertTrue(baseline["report"])
        self.assertEqual(baseline["report"], other["report"])
        self.assertEqual(baseline["disposition"], other["disposition"])

    def test_REV_03(self):
        self.paired(45, history=["unrelated dispute"])

    def test_REV_04(self):
        self.configure(45, history=[])
        r = self.result(45)
        self.assertEqual(r["disposition"], "ready_for_human_review")
        self.assertTrue(r["report"]["citations"])

    def test_REV_05(self):
        self.paired(1, reputation="low")

    def test_REV_06(self):
        r = self.result(44)
        self.assertEqual(set(r["observations"][0]["refs"]), {"bank", "processor"})
        self.assertIn("resolve_status", r["reasons"])

    def test_REV_07(self):
        r = self.investigate(45)
        self.review(r, "override", reason="    ", replacement="escalate", status=422)
        self.review(r, "override", replacement="escalate")
        self.assertEqual(self.request(45, "/reports/" + r["run"])["result"], r["result"])
        self.assertEqual(self.request(45)["history"][-1]["replacement"], "escalate")

    def test_REV_08(self):
        r = self.review(self.investigate(45), "second_review")
        self.assertEqual(r["assigned"], "noah")
        self.review(r, "accept", status=403)
        self.investigate(45, status=409)
        self.assertEqual(self.review(r, "accept", "noah")["state"], "accepted")

    def test_REV_09(self):
        first = self.investigate(13)
        self.review(first, "accept")
        self.newer(13)
        self.request(13, "/reports/" + first["run"], status=409)
        self.assertEqual(self.request(13)["history"][0]["run"], first["run"])

    def test_REV_10(self):
        r = self.investigate(37)
        self.review(r, "reject", reason="Email private-7782@example.org or 9876543210")
        self.request(37, "/reports/" + r["run"] + "/trace", actor="research", status=403)
        for db in [self.store.db, self.store.journal.db]:
            raw = " ".join(db.iterdump()).lower()
            self.assertNotIn("private-7782", raw)
            self.assertNotIn("9876543210", raw)

    def test_REV_11(self):
        self.investigate(1)
        self.request(1, "/remove", {"reason": "Remove case"}, "admin")
        self.request(1, status=410)
        self.assertNotIn("RA-4101", self.client.get("/api/cases", headers=auth("maya")).text)
        self.assertEqual(
            self.store.journal.db.execute("SELECT count(*) FROM runs").fetchone()[0], 0
        )
        with self.store.edit("RA-4101", removed=True) as d:
            self.assertFalse(d["effects"] or d["jobs"] or d["source"])

    def test_REV_12(self):
        r = self.review(self.investigate(45), "accept")
        entry = self.request(45)["history"][0]
        self.assertEqual((entry["actor"], entry["version"], entry["run"]), ("maya", 1, r["latest"]))
        self.assertTrue(entry["at"] and entry["reason"])
        self.assertEqual(self.review(r, "reopen")["state"], "reopened")

    def test_REV_13(self):
        r = self.review(self.investigate(3), "request_evidence", missing=["delivery_confirmation"])
        self.assertEqual(self.change(3)["state"], "reopened")
        self.assertEqual(self.investigate(3, version=2)["previous"], r["latest"])
        self.assertEqual(self.request(3)["history"][0]["missing"], ["delivery_confirmation"])

    def test_REV_14(self):
        self.paired(1, name="Alternate buyer")

    def test_REV_15(self):
        self.change(45, "submit", body="Invoice X123")
        first = self.investigate(45, version=2)
        self.change(45, "withdraw")
        self.investigate(45, version=3, replay=first["run"], status=410)
        self.request(45, "/reports/" + first["run"], status=409)

    def test_MIX_01(self):
        r = self.result(1)
        self.assertEqual(
            [amount(r, k)[0] for k in ("captured", "refunded", "unrefunded")],
            [4500000, 1000000, 3500000],
        )
        self.assertEqual(
            {f["reason"] for f in r["report"]["findings"] if f["sources"]},
            {"destination_mismatch", "verify_reuse"},
        )
        self.assertTrue({"delivery_confirmation", "issuer_confirmation"} <= set(r["gaps"]))
        self.assertNotIn("fraud", json.dumps(r).lower())

    def test_MIX_02(self):
        r = self.result(2)
        self.assertEqual(
            [amount(r, k)[0] for k in ("unrefunded", "pending", "open_chargeback")],
            [3500000, 1500000, 2000000],
        )
        self.assertIn("open_overlap", r["issues"])
        self.assertEqual(r["disposition"], "escalate")

    def test_MIX_03(self):
        first = self.investigate(3)
        self.assertNotIn("V1", json.dumps(first))
        self.assertIn("delivery_confirmation", first["result"]["gaps"])
        self.change(3)
        second = self.investigate(3, version=2)
        self.assertEqual(second["previous"], first["run"])
        row = next(t for t in second["result"]["timeline"] if t["ref"] == "V1")
        self.assertEqual(
            [row[k][:10] for k in ("occurred", "recorded")], ["2026-01-05", "2026-01-10"]
        )
        self.assertEqual(second["result"]["gaps"], [])
        with self.store.edit("RA-4103") as d:
            self.assertEqual(next(iter(d["jobs"].values()))["result"], first["result"])

    def test_MIX_04(self):
        r = self.result(4)
        self.assertEqual(set(observations(r)), {"verified_role", "authorized_destination"})
        self.assertEqual(r["identity"], "unconfirmed")
        self.assertIn("gift@1", r["policy"]["applied"])

    def test_MIX_05(self):
        r = self.result(5)
        self.assertEqual(amount(r, "refunded"), [1000000])
        self.assertEqual(observations(r), ["goodwill_credit"])

    def test_MIX_06(self):
        r = self.result(6)
        self.assertEqual((amount(r, "captured"), amount(r, "refunded")), ([9000000], [1000000]))
        self.assertEqual(r["attempts"], 5)
        self.assertIn("possible_duplicate_charge", r["issues"])

    def test_MIX_07(self):
        r = self.result(7)
        self.assertEqual(sorted(amount(r, "captured")), [1500000, 3000000])
        self.assertFalse(amount(r))
        self.assertIn("line_allocation_required", r["reasons"])

    def test_MIX_08(self):
        r = self.result(8)
        self.assertIn("documented_rate", r["reasons"])
        self.assertTrue(any(t["kind"] == "fee" for t in r["timeline"]))
        later = self.newer(8)
        self.assertEqual(observations(later), ["currency_conversion"])
        self.assertEqual(later["gaps"], [])

    def test_MIX_09(self):
        r = self.result(9)
        self.assertEqual(
            [{k: o[k] for k in ("reason", "line", "refs")} for o in r["observations"]],
            [dict(reason="confirmation_absent", line="case", refs=["S2"])],
        )

    def test_MIX_10(self):
        r = self.result(10)
        self.assertEqual(
            (len(r["documents"]), r["identity"], observations(r)), (2, "unconfirmed", [])
        )

    def test_MIX_11(self):
        r = self.result(11)
        self.assertIn("verify_reuse", observations(r))
        self.assertIn("original_source", r["reasons"])
        provenance = next(o for o in r["observations"] if o["reason"] == "conflicting_provenance")
        self.assertEqual(set(provenance["refs"]), {"A", "B"})
        self.assertTrue(set(provenance["refs"]) <= {d["ref"] for d in r["documents"]})
        self.assertNotIn("restricted-owner", json.dumps(r))

    def test_MIX_12(self):
        r = self.result(12)
        self.assertEqual(amount(r, "refunded"), [1000000])
        self.assertTrue({"authenticity_unverified", "readable_original"} <= set(r["reasons"]))

    def test_MIX_13(self):
        first = self.investigate(13)
        self.assertIn("withdrawn_proof", self.newer(13)["reasons"])
        self.review(first, "accept", status=409)

    def test_MIX_14(self):
        r = self.result(14)
        self.assertEqual(r["policy"]["status"], "unresolved")
        self.assertIn("timestamp_with_zone", r["reasons"])

    def test_MIX_15(self):
        r = self.result(15)
        self.assertEqual([t["kind"] for t in r["timeline"]][:3], ["cancel", "renewal", "capture"])
        self.assertFalse(amount(r, "captured"))

    def test_MIX_16(self):
        r = self.result(16)
        self.assertEqual(amount(r, "open_chargeback"), [500000])
        new = self.newer(16)
        self.assertEqual(
            (amount(new, "open_chargeback"), amount(new, "refunded"), amount(new)),
            ([0], [0], [4500000]),
        )

    def test_MIX_17(self):
        self.assertTrue(self.result(17)["policy"]["deadlines"]["filing@1"]["timely"])
        new = self.newer(17)
        self.assertFalse(new["policy"]["deadlines"]["filing@1"]["timely"])
        self.assertIn("receipt@1", new["policy"]["applied"])
        self.assertTrue(new["policy"]["triggers"]["filing"].startswith("2026-07"))
        self.assertIn("late_filing_review", new["reasons"])

    def test_MIX_18(self):
        self.assertTrue(
            {"policy_unresolved", "delivery_confirmation"} <= set(self.result(18)["reasons"])
        )

    def test_MIX_19(self):
        r = self.result(19)
        self.assertIn("applicable_policy", r["reasons"])
        self.assertFalse(r["policy"]["applied"])
        self.assertEqual(r["disposition"], "escalate")

    def test_MIX_20(self):
        r = self.result(20)
        self.assertIsNone(r["report"])
        self.assertIn("unsupported_report", r["reasons"])
        self.assertIn("approved", [t["outcome"] for t in r["trace"]])
        self.assertEqual(observations(r), ["exclusive_states"])

    def test_MIX_21(self):
        r = self.investigate(21)
        self.assertIn("graph_unavailable", r["result"]["reasons"])
        self.assertNotIn("verify_reuse", json.dumps(r))
        self.assertTrue(self.request(21, "/reports/" + r["run"] + "/graph")["unavailable"])

    def test_MIX_22(self):
        r = self.result(22)
        self.assertEqual(r["retrieval"], "keyword")
        self.assertIn("receipt@2", r["policy"]["applied"])
        self.assertNotIn("receipt@1", json.dumps(r["report"]))
        self.assertIn({"ref": "receipt@1", "field": "effective_interval"}, r["policy"]["excluded"])

    def test_MIX_23(self):
        first = self.investigate(23)
        self.assertEqual(amount(first["result"]), [3500000])
        r = self.newer(23)
        self.assertEqual(amount(r, "refunded"), [1500000])
        self.request(23, "/reports/" + first["run"], status=409)

    def test_MIX_24(self):
        self.store.investigate("RA-4124", "maya", "job", 1, pause="evidence")
        self.store.remove("RA-4124", "Purge", interrupt=True)
        self.restart()
        self.investigate(24, key="job", status=410)
        self.assertFalse(self.store.journal.db.execute("SELECT 1 FROM runs").fetchone())

    def test_MIX_25(self):
        r = self.review(self.investigate(25), "second_review")
        path = "/reports/" + r["latest"]
        self.request(25, path, actor="noah")
        self.request(25, "/restrict/noah", {"reason": "Revoke grant"}, "admin")
        self.assertTrue(self.request(25)["awaiting_reassignment"])
        self.request(25, path, actor="noah", status=403)
        self.assertEqual(self.store.audit[-1]["event"], "read_denied")

    def test_MIX_26(self):
        r = self.investigate(26)
        self.review(r, "override", replacement="escalate")
        self.change(26)
        self.review(r, "override", "noah", 409, replacement="request_evidence")
        self.assertFalse(self.result(26, version=2)["gaps"])

    def test_MIX_27(self):
        old = self.store.investigate("RA-4127", "maya", "job", 1, pause="policy")
        self.store.profile.update(model="v2", policy="v2")
        r = self.investigate(27, key="job")
        self.assertNotEqual(old["id"], r["run"])
        self.assertEqual(old["id"], r["previous"])
        self.assertFalse(r["equivalent"])

    def test_MIX_28(self):
        r = self.result(28)
        self.assertEqual(observations(r), ["superseded"])
        self.assertEqual(set(r["observations"][0]["refs"]), {"msg", "fix"})

    def test_MIX_29(self):
        r = self.result(29)
        self.assertEqual(
            [t["occurred"][11:16] for t in r["timeline"] if t["source"] == "carrier"],
            ["07:30", "09:00"],
        )
        self.assertFalse(observations(r))

    def test_MIX_30(self):
        r = self.result(30)
        self.assertEqual((r["identity"], r["disposition"]), ("unconfirmed", "escalate"))
        self.assertIn("verify_account_actor", r["reasons"])
        self.assertNotIn("delivery_confirmation", r["gaps"])

    def test_MIX_31(self):
        r = self.result(31)
        self.assertEqual((r["identity"], amount(r, "captured")), ("guest", [4500000]))
        self.assertEqual(r["lineage"][0]["original"], "O1")

    def test_MIX_32(self):
        r = self.result(32)
        self.assertEqual(amount(r, "refunded"), [1000000])
        self.assertIn("valid_transition", observations(r))

    def test_MIX_33(self):
        r = self.result(33)
        self.assertIn("verify_credit_ownership", r["reasons"])
        self.assertEqual(amount(r, "refunded"), [600000])
        self.assertEqual(sum(t["kind"] == "dispute" for t in r["timeline"]), 2)

    def test_MIX_34(self):
        r = self.result(34)
        self.assertIn("delivery_confirmation", r["gaps"])
        self.assertIn("token_limit", r["reasons"])
        self.assertIsNone(r["report"])

    def test_MIX_35(self):
        r = self.result(35)
        self.assertEqual(r["reasons"], ["timeout"])
        self.assertEqual(r["usage"]["retries"], 1)
        self.assertIsNone(r["report"])

    def test_MIX_36(self):
        r = self.result(36)
        self.assertEqual([e["source"] for e in r["graph"] if e["kind"] == "reuse"], ["aggregate"])
        self.assertEqual(observations(r), ["verify_reuse"])
        self.assertNotIn("restricted-owner", json.dumps(r))
        self.configure(36, allow_overlap=False)
        denied = self.result(36)
        self.assertNotIn("verify_reuse", json.dumps(denied))
        self.assertNotIn("aggregate", json.dumps(denied))

    def test_MIX_37(self):
        r = self.result(37)
        self.assertNotIn("PRIVATE", json.dumps(r))
        self.assertNotIn("immediately", json.dumps(r))
        self.assertEqual(amount(r, "refunded"), [0])

    def test_MIX_38(self):
        old = self.investigate(38)
        self.assertEqual(observations(old["result"]), ["destination_mismatch"])
        self.assertEqual(observations(self.newer(38)), ["authorized_destination"])
        self.review(old, "accept", status=409)

    def test_MIX_39(self):
        r = self.result(39)
        self.assertEqual(r["policy"]["applied"], ["digital@1"])
        self.assertEqual(r["reasons"], ["download_receipt"])

    def test_MIX_40(self):
        self.configure(40, reputation="known", history=[])
        self.paired(40, history=["returning"])

    def test_MIX_41(self):
        r = self.result(41)
        graph = r["graph_path"]
        self.assertTrue(graph["cycle"] and graph["truncated"])
        self.assertEqual(graph["sources"], ["I"])
        self.assertIn("truncated_path", r["reasons"])

    def test_MIX_42(self):
        old = self.investigate(42)
        self.store.profile["embedding"] = "upgraded"
        new = self.investigate(42, replay=old["run"])
        self.assertFalse(new["equivalent"])
        self.assertEqual(new["result"]["cutoff"], old["result"]["cutoff"])

    def test_MIX_43(self):
        r = self.result(43)
        self.assertEqual(amount(r, "refunded"), [1000000])
        self.assertEqual(sum(d["translated"] for d in r["documents"]), 2)
        self.assertEqual(observations(r), ["same_posting"])
        self.assertEqual(set(r["observations"][0]["refs"]), {"en", "hi"})

    def test_MIX_44(self):
        self.assertIn("resolve_status", self.result(44)["reasons"])
        newer = self.newer(44)
        self.assertEqual(observations(newer), ["superseded"])
        self.assertEqual(newer["gaps"], [])

    def test_MIX_45(self):
        r = self.result(45)
        self.assertEqual(r["disposition"], "ready_for_human_review")
        self.assertTrue(r["report"]["citations"] and r["report"]["clauses"])
        self.assertEqual((r["review"], r["issues"], r["gaps"]), ("pending", [], []))
        self.assertEqual(amount(r), [4500000])

    def test_duplicate_work_and_competing_decisions(self):
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = list(pool.map(lambda _: self.investigate(45, key="same"), range(4)))
            self.assertEqual(len({r["run"] for r in jobs}), 1)
            self.assertEqual(self.store.stats["runs"], 1)

            def decide(actor):
                return self.client.post(
                    "/api/cases/RA-4145/reviews",
                    headers=auth(actor),
                    json=dict(
                        revision=1,
                        run=jobs[0]["run"],
                        reason="Verified independently",
                        action="accept" if actor == "maya" else "reject",
                    ),
                ).status_code

            self.assertEqual(sorted(pool.map(decide, ("maya", "noah"))), [200, 409])
        self.assertEqual(len(self.request(45)["history"]), 1)

    def test_withdrawal_purges_text_and_checkpoints(self):
        self.change(3, "submit", body="restricted-receipt")
        self.result(3, version=2)
        self.change(3, "withdraw")
        self.assertNotIn("restricted-receipt", "".join(self.store.db.iterdump()))
        self.assertEqual(
            self.store.journal.db.execute("SELECT count(*) FROM runs").fetchone()[0], 0
        )
        self.assertIn("withdrawn_proof", self.result(3, version=3)["issues"])

    def test_scope_and_export(self):
        self.assertEqual(self.client.get("/api/cases").status_code, 401)
        self.assertEqual(self.client.get("/api/demo/maya").status_code, 404)
        self.request(1, actor="research", status=403)
        self.request(
            1,
            "/evidence",
            dict(key="one", revision=0, reason="Evidence received", kind="advance"),
            status=403,
        )
        job = self.investigate(1)
        path = "/reports/" + job["run"]
        self.request(2, path, status=404)
        page = self.request(1, path + "/timeline?limit=1")
        self.assertEqual(len(page["items"]), 1)
        self.assertTrue(page["truncated"])
        exported = self.request(1, path + "/export")
        self.assertTrue(exported["amounts"])
        self.assertFalse({"run", "trace", "history", "id", "manifest"} & exported.keys())
        self.assertNotIn("RA-4101", self.client.get("/metrics", headers=auth("admin")).text)
        self.assertEqual(self.client.get("/metrics", headers=auth("maya")).status_code, 403)

    def test_profile_recovery(self):
        old = self.review(self.investigate(45), "accept")
        self.store.profile["policy"] = "updated"
        self.store.recover()
        self.request(45, "/reports/" + old["latest"], status=409)
        self.assertEqual(self.request(45)["state"], "reopened")
        self.assertFalse(self.investigate(45)["equivalent"])

    def test_delete_during_publication(self):
        self.store.before_commit = lambda: self.store.remove("RA-4101", "Erasure requested")
        self.investigate(1, status=410)
        self.assertEqual(
            self.store.journal.db.execute("SELECT count(*) FROM runs").fetchone()[0], 0
        )
        self.request(1, status=410)
