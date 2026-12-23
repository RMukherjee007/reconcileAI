"""Round trip through real PostgreSQL, Neo4j, local MiniLM and embedded Qdrant."""

import unittest
from dataclasses import replace

import psycopg
from qdrant_client import QdrantClient

from backend.agent_tools import bind_review
from backend.entities import Edge, node
from backend.evidence_store import Review, load, submit
from backend.ledger_store import append, pin
from backend.phase4 import review_case
from backend.policy import Item
from backend.projections import Index, MiniLM, NeoProjection, StaleProjection
from backend.retrieval import Query
from backend.workflow import Workflow
from evaluation.database import isolated_database
from evaluation.services import isolated_graph
from simulator.reference import jan
from tests.test_documents import doc
from tests.test_finance import P, R, e


class ProjectionChecks(unittest.TestCase):
    def test_evidence_round_trip(self):
        with (
            isolated_database() as connect,
            connect("owner") as owner,
            connect("ingest") as ingest,
            connect("reviewer") as reader,
        ):
            a = doc("Invoice I42\nOrder A\nTxn P INR 1000.00")
            foreign = replace(a, case="secret", ref="hidden")
            owner.execute(
                "INSERT INTO investigation.case_scope VALUES ('rai_test_reviewer','case',%s,100,true)",
                (jan(9),),
            )
            route = Edge("case", "mapped", 1, 2, jan(2), "order", "paid_by", "payment", "D", jan(2))
            opts = dict(confirmed_invoice=True, links=[route], declared={"order", "payment"})
            first = submit(ingest, a, **opts)
            self.assertEqual(first, submit(ingest, a, **opts))
            with self.assertRaises(psycopg.errors.RaiseException):
                submit(ingest, replace(a, data=b"other"))
            second = submit(ingest, foreign, confirmed_invoice=True)
            self.assertEqual(
                owner.execute("SELECT count(*) FROM investigation.content_blob").fetchone()[0], 1
            )
            self.assertEqual(
                owner.execute("SELECT count(*) FROM investigation.artifact").fetchone()[0], 2
            )
            with self.assertRaises(PermissionError):
                load(reader, "secret", jan(8), second)
            with self.assertRaises(PermissionError):
                load(reader, "case", jan(10), second)
            with self.assertRaises(PermissionError):
                load(reader, "case", jan(8), second + 1)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                reader.execute("SELECT * FROM investigation.content_blob")
            with (
                connect("evaluator") as evaluator,
                self.assertRaises(psycopg.errors.InsufficientPrivilege),
            ):
                load(evaluator, "case", jan(8), second)
            self.assertNotIn("reuse/D", load(reader, "case", jan(8), first)[1].edges)
            append(ingest, [P, R, e("H", "coverage", day=8, state="complete")])
            pin(reader, "case", "book", jan(8))
            root = node("dispute", "case")
            with isolated_graph() as driver:
                client = QdrantClient(":memory:")
                self.addCleanup(client.close)
                index = Index(MiniLM(), client)
                projection = NeoProjection(driver, "review")
                review = Review(
                    reader, "case", jan(8), second, index, projection, ledger_run="book"
                )
                packet, graph = review.rebuild()
                self.assertEqual(list(packet.active), ["D"])
                self.assertEqual(packet.conflicts[0]["ledger"]["value"], "INR 4500000")
                self.assertEqual(review.walk(root, "refund")["sources"], ["P", "R"])
                self.assertEqual(review.walk("order", "payment")["nodes"], ["order", "payment"])
                r = review.walk(root, "invoice")
                self.assertIn("reuse/D", r["refs"])
                self.assertNotIn("hidden", str(r))
                self.assertEqual(r["sources"], ["D"])
                item = Item(
                    "phone",
                    jan(1),
                    jan(5),
                    "IN",
                    "order",
                    proofs=(("gift_instruction", False, "order"),),
                )
                query = Query("invoice payment amount", "P", ("amount",), root, "invoice")
                assessment = review_case(review, [item], query, mode="reranked")
                self.assertEqual(assessment["disposition"], "withhold")
                self.assertEqual(
                    {f["reason"] for f in assessment["comparison"]["findings"]},
                    {"exclusive_amounts", "verify_reuse"},
                )
                self.assertIn("receipt@1", dict(assessment["policy_rank"]["phone"]))
                self.assertNotIn("digital@1", dict(assessment["policy_rank"]["phone"]))
                self.assertNotIn("hidden", str(assessment))
                workflow = Workflow(
                    bind_review(review, [item], revision="one", query=query), "db-assessment"
                )
                result = workflow.run()
                self.assertEqual(result["execution"], "completed", result["reasons"])
                self.assertEqual(result["disposition"], "escalate")
                self.assertNotIn("hidden", str(result))
                self.assertEqual(
                    {f["reason"] for f in result["report"]["findings"]},
                    {"exclusive_amounts", "verify_reuse"},
                )
                exact = review.search("amount INR", exact=True)
                hits = review.search("amount INR")
                self.assertTrue(hits)
                self.assertEqual([c for c, _ in hits], [c for c, _ in exact])
                for (c, score), (_, reference) in zip(hits, exact, strict=True):
                    self.assertAlmostEqual(score, reference, places=5)
                    self.assertTrue(packet.verify(c, packet.active.values(), packet.grant))
                client.set_payload(
                    index.collection, payload={"snapshot": "old"}, points=list(index.ids)
                )
                self.assertFalse(review.search("amount INR"))
                with self.assertRaises(StaleProjection):
                    review_case(review, [item], query, mode="vector")
                review.rebuild()
                self.assertTrue(review.search("amount INR"))
                with driver.session() as session:
                    session.run("MATCH (:RAI)-[r:RELATED]->() SET r.kind='wrong'").consume()
                with self.assertRaises(StaleProjection):
                    review.walk(root, "invoice")
                review.rebuild()
                owner.execute("INSERT INTO investigation.restriction(case_id) VALUES('secret')")
                with self.assertRaises(StaleProjection):
                    review.walk(root, "invoice")
                self.assertNotIn("reuse/D", review.rebuild()[1].edges)
                owner.execute("UPDATE investigation.case_scope SET allow_overlap=false")
                with self.assertRaises(StaleProjection):
                    review.search("invoice")
                with self.assertRaises(StaleProjection):
                    review.walk(root, "invoice")
                review.rebuild()
                with self.assertRaises(PermissionError):
                    review.walk(root, "cross_case")
                b = replace(a, version=2, recorded=jan(4), data=b"Invoice I42\nTxn P INR 2100.00")
                review.mark = submit(ingest, b, confirmed_invoice=True)
                with self.assertRaises(StaleProjection):
                    review.walk("order", "payment")
                with self.assertRaises(StaleProjection):
                    review.search("amount")
                new, changed = review.rebuild()
                self.assertEqual(packet.invalidated(new), ["D"])
                self.assertEqual(graph.invalidated(changed, ["mapped"]), ["mapped"])
                self.assertNotIn("order", changed.nodes)
                self.assertEqual({c.span.version for c, _ in review.search("amount")}, {2})
                self.assertEqual(
                    load(reader, "case", jan(3), review.mark)[0].active["D"].version, 1
                )
                third = submit(
                    ingest, replace(b, data=b"", version=3, withdrawn=True, recorded=jan(5))
                )
                self.assertGreater(third, review.mark)
                with self.assertRaises(StaleProjection):
                    review.search("invoice")
                self.assertFalse(review.rebuild()[0].claims)
                self.assertEqual(review.search("invoice"), [])
                self.assertFalse(review.walk(root, "invoice")["refs"])
                owner.execute("INSERT INTO investigation.restriction(case_id) VALUES('case')")
                self.assertEqual(workflow.run()["reasons"], ["access_denied"])
                with self.assertRaises(PermissionError):
                    review_case(review, [item], query, mode="rules")
                with self.assertRaises(PermissionError):
                    review.search("invoice")
                with self.assertRaises(PermissionError):
                    review.walk(root, "invoice")
