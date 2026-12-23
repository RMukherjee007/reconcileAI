"""Service recovery against isolated databases."""

import unittest

from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from backend.api import create_app
from backend.projections import MiniLM
from backend.review_index import ReviewIndex
from backend.reviews import Store
from evaluation.database import isolated_database
from evaluation.delivery import measure
from evaluation.services import isolated_graph


class Recovery(unittest.TestCase):
    def test_real_services(self):
        with isolated_database() as connect, isolated_graph() as driver:
            client = QdrantClient(":memory:")
            self.addCleanup(client.close)
            replica = ReviewIndex(driver, MiniLM(), client)
            owner = connect("owner")
            store = Store(connection=owner, replica=replica)
            self.addCleanup(store.close)
            api = TestClient(
                create_app(store, tokens={"check": "maya"}),
                headers={"Authorization": "Bearer check"},
            )
            url = "/api/cases/RA-4103/investigations"
            first = api.post(url, json={"version": 1, "key": "a"}).json()
            self.assertEqual(first["result"]["retrieval"], "hybrid")
            with driver.session() as session:
                session.run(
                    "MATCH (m:Manifest {scope:'delivery-RA-4103'}) SET m.version='stale'"
                ).consume()
            replica.indexes["RA-4103"].key = None
            self.assertEqual(
                api.post(url, json={"version": 1, "key": "b"}).json()["result"]["retrieval"],
                "hybrid",
            )
            store.failed_target = "graph"
            store.ingest(
                "RA-4103",
                "ingest",
                dict(key="late", revision=2, kind="advance", reason="New record"),
            )
            store.failed_target = None
            store.recover()
            second = api.post(url, json={"version": 2, "key": "c"}).json()
            self.assertEqual(second["result"]["gaps"], [])
            from unittest.mock import patch

            with patch.object(replica, "vector", side_effect=ConnectionError):
                degraded = api.post(url, json={"version": 2, "key": "fallback"}).json()
                self.assertEqual(degraded["result"]["retrieval"], "keyword")
                self.assertEqual(degraded["result"]["disposition"], "ready_for_human_review")
            target = replica.indexes["RA-4103"].collection
            store.remove("RA-4103", "Test deletion")
            self.assertFalse(client.collection_exists(target))
            self.assertEqual(api.get("/api/cases/RA-4103").status_code, 410)
            # Checkpoint and resume over a different database session with no filesystem journal.
            paused = store.investigate("RA-4113", "maya", "persisted", 1, pause="transactions")
            with connect("owner") as next_session:
                resumed = Store(connection=next_session, replica=replica)
                done = resumed.investigate("RA-4113", "maya", "persisted", 1)
                self.assertEqual(paused["id"], done["run"])
                self.assertEqual(
                    sum(t["stage"] == "transactions" for t in done["result"]["trace"]), 1
                )
            measure(store)
            store.before_commit = owner.close
            self.assertEqual(
                api.post(url.replace("4103", "4145"), json={"version": 1, "key": "d"}).status_code,
                503,
            )
            self.assertEqual(api.get("/api/health").status_code, 503)
            with connect("owner") as check:
                self.assertIsNone(Store(connection=check).detail("RA-4145", "maya")["latest"])
