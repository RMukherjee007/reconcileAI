"""PostgreSQL integration checks. Only use a fresh, disposable cluster."""

import unittest
from contextlib import ExitStack
from datetime import datetime

from psycopg.errors import InsufficientPrivilege, UniqueViolation
from psycopg.types.json import Jsonb

from backend.runtime import run
from backend.storage import ingest, read
from backend.temporal import Grant
from evaluation.database import isolated_database, migrate
from simulator.population import DEFAULT, decode, rows
from simulator.reference import generate, jan, render


def load(root, ingest_db, evaluator_db):
    """Separate connections. No evaluator fields are stored in operational tables."""
    with evaluator_db.transaction(), evaluator_db.cursor() as cursor:
        with cursor.copy("COPY scoring.answer FROM STDIN") as stream:
            for row in rows(root / "answers.jsonl"):
                stream.write_row((row["case_id"], Jsonb(row)))
    with ingest_db.transaction(), ingest_db.cursor() as cursor:
        with cursor.copy("COPY investigation.transaction_record FROM STDIN") as stream:
            for tx in rows(root / "transactions.jsonl"):
                stream.write_row(
                    tuple(
                        tx[key]
                        for key in (
                            "transaction_id",
                            "customer_id",
                            "merchant_id",
                            "purchased",
                            "amount_minor",
                            "case_id",
                        )
                    )
                )
        ingest(
            ingest_db,
            (decode(r) for r in rows(root / "observations.jsonl")),
            rows(root / "documents.jsonl"),
        )


class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        connect = stack.enter_context(isolated_database())
        for role in ("owner", "runtime", "ingest", "reviewer", "evaluator"):
            setattr(cls, role + "_db", stack.enter_context(connect(role)))
        migrate(cls.owner_db)
        load(DEFAULT, cls.ingest_db, cls.evaluator_db)
        cls.world = generate("MIX-03")
        cls.case = cls.world.case_id
        ingest(cls.ingest_db, render(cls.world))
        cls.owner_db.execute(
            "INSERT INTO investigation.case_scope VALUES (%s,%s,%s,100,false)",
            ("rai_test_runtime", cls.case, jan(8)),
        )

    def test_isolated_answer_key(self):
        self.assertEqual(
            self.evaluator_db.execute("SELECT count(*) FROM scoring.answer").fetchone(), (2000,)
        )
        for db in self.runtime_db, self.reviewer_db, self.ingest_db:
            with self.assertRaises(InsufficientPrivilege):
                db.execute("SELECT * FROM scoring.answer")
        for db in self.runtime_db, self.reviewer_db, self.evaluator_db, self.ingest_db:
            with self.assertRaises(InsufficientPrivilege):
                db.execute("SELECT * FROM investigation.observation")
            with self.assertRaises(InsufficientPrivilege):
                db.execute("UPDATE investigation.case_scope SET allow_overlap=true")
        with self.assertRaises(InsufficientPrivilege):
            self.runtime_db.execute("DELETE FROM investigation.observation")
        for db in self.ingest_db, self.evaluator_db:
            with self.assertRaises(InsufficientPrivilege):
                read(db, self.case, jan(8), 100)

    def test_scoped_replay_and_deletion(self):
        ceiling = jan(10)
        records = read(self.runtime_db, self.case, ceiling, 100)
        self.assertNotIn("S1", {r.ref for r in records})
        with self.assertRaises(PermissionError):
            read(self.reviewer_db, self.case, ceiling, 100)
        self.owner_db.execute(
            "INSERT INTO investigation.case_scope VALUES (%s,%s,%s,100,false)",
            ("rai_test_reviewer", self.case, ceiling),
        )
        try:
            later = read(self.reviewer_db, self.case, ceiling, 100)
            self.assertIn("S1", {r.ref for r in later})
            self.assertEqual(read(self.reviewer_db, self.case, jan(8), 100), records)
        finally:
            self.owner_db.execute(
                "DELETE FROM investigation.case_scope WHERE actor='rai_test_reviewer'"
            )
        with self.assertRaises(PermissionError):
            read(self.reviewer_db, self.case, ceiling, 100)

    def test_population_and_document_scope(self):
        self.assertEqual(
            self.owner_db.execute(
                "SELECT count(*) FROM investigation.transaction_record"
            ).fetchone(),
            (50000,),
        )
        label = self.evaluator_db.execute(
            "SELECT truth FROM scoring.answer WHERE truth->>'fault'='late_scan' LIMIT 1"
        ).fetchone()[0]
        case = label["case_id"]
        cutoff = datetime.fromisoformat(label["cutoff"])
        with self.assertRaises(PermissionError):
            read(self.runtime_db, case, cutoff, 100)
        self.owner_db.execute(
            "INSERT INTO investigation.case_scope VALUES (%s,%s,%s,100,false)",
            ("rai_test_runtime", case, cutoff),
        )
        try:
            documents = self.runtime_db.execute(
                "SELECT ref FROM investigation.read_documents(%s,%s,100)",
                (case, cutoff.replace(year=2027)),
            ).fetchall()
            self.assertIn(("O",), documents)
            self.assertNotIn(("S",), documents)
            packet = run(
                read(self.runtime_db, case, cutoff, 100),
                case,
                cutoff,
                100,
                Grant("reviewer", case),
                dataset="population-v1",
                storage="postgresql-001",
            )
            self.assertEqual(packet["requests"], ["delivery_evidence"])
            self.assertEqual(packet["balance"]["unrefunded_minor"], label["expected_unrefunded"])
        finally:
            self.owner_db.execute("DELETE FROM investigation.case_scope WHERE case_id=%s", (case,))

    def test_atomic_rollback(self):
        new = render(generate("MIX-45"))
        with self.assertRaises(UniqueViolation):
            ingest(self.ingest_db, (*new, *render(self.world)))
        count = self.owner_db.execute(
            "SELECT count(*) FROM investigation.observation WHERE case_id=%s", (new[0].case_id,)
        ).fetchone()
        self.assertEqual(count, (0,))

    def test_removal_suspends_evidence_and_documents(self):
        world = generate("MIX-01", 73)
        case = world.case_id
        ingest(
            self.ingest_db,
            render(world),
            [{"case_id": case, "ref": "O1", "version": 1, "body": "synthetic order"}],
        )
        self.owner_db.execute(
            "INSERT INTO investigation.case_scope VALUES (%s,%s,%s,100,false)",
            ("rai_test_reviewer", case, jan(8)),
        )
        self.assertNotIn("L1", {r.ref for r in read(self.reviewer_db, case, jan(8), 100)})
        query = "SELECT count(*) FROM investigation.read_documents(%s,%s,100)"
        self.assertEqual(self.reviewer_db.execute(query, (case, jan(8))).fetchone(), (1,))
        self.owner_db.execute(
            "INSERT INTO investigation.restriction (case_id) VALUES (%s)", (case,)
        )
        with self.assertRaises(PermissionError):
            read(self.reviewer_db, case, jan(8), 100)
        self.assertEqual(self.reviewer_db.execute(query, (case, jan(8))).fetchone(), (0,))


class LedgerPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        connect = stack.enter_context(isolated_database())
        cls.owner = stack.enter_context(connect("owner"))
        cls.writer = stack.enter_context(connect("ingest"))
        cls.reader = stack.enter_context(connect("runtime"))
        cls.unassigned = stack.enter_context(connect("reviewer"))
        migrate(cls.owner)

    def scope(self, case):
        self.owner.execute(
            "INSERT INTO investigation.case_scope VALUES (%s,%s,%s,%s,false)",
            ("rai_test_runtime", case, jan(10), 100),
        )

    def test_pinned_replay_and_revocation(self):
        from dataclasses import replace

        from backend.ledger_store import append, pin, read_ledger
        from simulator.ledger import mixed

        events = mixed()
        case = events[0].case_id
        self.scope(case)
        append(self.writer, events)
        mark = pin(self.reader, case, "early", jan(8))
        early = read_ledger(self.reader, case, "early")
        self.assertEqual(early["legs"][0]["unrefunded"], 3500000)
        with self.assertRaises(PermissionError):
            read_ledger(self.unassigned, case, "early")
        with self.assertRaises(InsufficientPrivilege):
            pin(self.reader, case, "future", jan(11))
        append(
            self.writer,
            [replace(events[1], ref="edit", previous="R", amount=500000, recorded=jan(8))],
        )
        self.assertEqual(mark, pin(self.reader, case, "early", jan(8)))
        self.assertEqual(early, read_ledger(self.reader, case, "early"))
        pin(self.reader, case, "next", jan(8))
        self.assertEqual(read_ledger(self.reader, case, "next")["legs"][0]["unrefunded"], 4000000)
        self.owner.execute("INSERT INTO investigation.restriction(case_id) VALUES (%s)", (case,))
        with self.assertRaises(PermissionError):
            read_ledger(self.reader, case, "early")

    def test_receipts_outbox_and_allocations(self):
        from dataclasses import replace

        from backend.events import split
        from backend.ledger_store import append, pin, project, read_ledger
        from simulator.ledger import mixed

        case = "alloc"
        self.scope(case)
        p = replace(mixed()[0], case_id=case, parts=split(4500000, ["phone", "cable"]), line="")
        collision = replace(p, amount=3, parts=())
        dispute = replace(
            p, ref="D", key="D", kind="dispute", amount=0, parts=(), line="cable", parent="P"
        )
        receipts = append(self.writer, [p, p, collision, dispute, replace(p, ref="bad", amount=-2)])
        self.assertEqual(
            [r[1] for r in receipts], ["accepted", "duplicate", "collision", "accepted", "rejected"]
        )
        for table, n in (
            ("ledger_event", 2),
            ("allocation", 2),
            ("dispute_line", 1),
            ("receipt", 5),
            ("projection_job", 2),
        ):
            self.assertEqual(
                self.owner.execute(
                    f"SELECT count(*) FROM investigation.{table} WHERE case_id='alloc'"
                ).fetchone(),
                (n,),
            )
        pin(self.reader, case, "review", jan(8))
        packet = read_ledger(self.reader, case, "review")
        self.assertEqual(packet["legs"][0]["captured"], 4500000)
        self.assertEqual(len(packet["quarantine"]), 2)
        with self.writer.transaction(force_rollback=True):
            self.assertGreaterEqual(project(self.writer), 2)
        processed = 0
        while count := project(self.writer, 1000):
            processed += count
        self.assertGreaterEqual(processed, 2)
        self.assertEqual(project(self.writer), 0)
        self.assertEqual(
            self.owner.execute(
                "SELECT count(*) FROM investigation.projected_ref WHERE case_id='alloc'"
            ).fetchone(),
            (2,),
        )
        with self.assertRaises(InsufficientPrivilege):
            project(self.reader)
        with self.assertRaises(InsufficientPrivilege):
            self.reader.execute("SELECT * FROM investigation.receipt")

    def test_rollback_and_namespace(self):
        from dataclasses import replace

        from backend.ledger_store import append
        from simulator.ledger import mixed

        first = replace(mixed()[0], case_id="rollback")
        with self.writer.transaction(force_rollback=True):
            append(self.writer, [first])
        for table in ("ledger_head", "ledger_event", "receipt", "projection_job"):
            self.assertEqual(
                self.owner.execute(
                    f"SELECT count(*) FROM investigation.{table} WHERE case_id='rollback'"
                ).fetchone(),
                (0,),
            )
        self.assertEqual(
            append(self.writer, [first, replace(first, account="other")]),
            [(1, "accepted"), (2, "accepted")],
        )

    def test_recording_scope_and_diagnostics(self):
        from dataclasses import replace

        from backend.ledger_store import append, pin, read_ledger
        from simulator.ledger import mixed

        case = "time-cap"
        self.scope(case)
        first = replace(mixed()[0], case_id=case)
        hidden = replace(first, ref="forbidden", kind="relationship", key="other", amount=0)
        late = replace(first, ref="later", key="later", recorded=jan(10))
        append(self.writer, [first, hidden, late])
        self.assertEqual(pin(self.reader, case, "old", jan(8)), 1)
        packet = read_ledger(self.reader, case, "old")
        self.assertEqual([r["ref"] for r in packet["timeline"]], ["P"])
        bad = replace(first, ref="bad", trusted_recording=False)
        collision = replace(first, amount=99, reason="conflicting payload")
        append(self.writer, [bad, collision])
        pin(self.reader, case, "new", jan(8))
        result = read_ledger(self.reader, case, "new")
        self.assertEqual(result["untrusted_count"], 1)
        self.assertNotIn(
            "conflicting payload",
            str(
                self.reader.execute(
                    "SELECT * FROM investigation.ledger_feed(%s,%s)", (case, "new")
                ).fetchall()
            ),
        )
        self.assertEqual(result["quarantine"], [(first.identity, "event_key_collision")])

    def test_persisted_population_balances(self):
        from collections import defaultdict

        from backend.events import opening_postings
        from backend.ledger_store import append, pin, read_ledger

        inputs = defaultdict(list)
        for r in rows(DEFAULT / "observations.jsonl"):
            inputs[r["case_id"]].append(decode(r))
        with self.writer.transaction():
            append(
                self.writer,
                (
                    fact
                    for observations in inputs.values()
                    for fact in opening_postings(observations)
                ),
            )
        # Permissions come from observable coverage markers only.
        scopes = [
            ("rai_test_runtime", case, next(r.recorded for r in observations if r.ref == "H7"))
            for case, observations in inputs.items()
        ]
        with self.owner.cursor() as cur:
            cur.executemany(
                "INSERT INTO investigation.case_scope VALUES (%s,%s,%s,100,false)", scopes
            )
        actual = {}
        with self.reader.transaction():
            for _, case, cutoff in scopes:
                pin(self.reader, case, "intake", cutoff)
                result = read_ledger(self.reader, case, "intake")
                actual[case] = result["legs"][0]["unrefunded"]
        expected = {r["case_id"]: r["expected_unrefunded"] for r in rows(DEFAULT / "answers.jsonl")}
        self.assertEqual(len(actual), 2000)
        self.assertEqual(actual, expected)
