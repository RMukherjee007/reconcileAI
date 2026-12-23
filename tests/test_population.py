import tempfile
import unittest
from pathlib import Path

from simulator.population import build, rows


class GeneratorTests(unittest.TestCase):
    def test_reproducible_and_non_destructive(self):
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "population"
            first = build(dataset, seed=1, scale=2)
            self.assertEqual(first, build(dataset, seed=1, scale=2))
            with self.assertRaises(FileExistsError):
                build(dataset, seed=2, scale=2)
            self.assertEqual(first["files"]["answers.jsonl"]["count"], 400)
            self.assertEqual(first["files"]["transactions.jsonl"]["count"], 10000)
            for file in ("observations.jsonl", "transactions.jsonl", "documents.jsonl"):
                for row in rows(dataset / file):
                    self.assertFalse(
                        {
                            "split",
                            "received_by_buyer",
                            "expected_disposition",
                            "fault",
                            "expected_unrefunded",
                        }.intersection(row)
                    )
            with (dataset / "answers.jsonl").open("a") as changed:
                changed.write("{}\n")
            with self.assertRaises(FileExistsError):
                build(dataset, seed=1, scale=2)
