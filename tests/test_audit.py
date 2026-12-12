from copy import deepcopy
import json
from pathlib import Path
import unittest

from research.audit import verify


class PublishedResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[1] / "evidence/serving"
        cls.history = list(map(json.loads, (cls.root / "paired.jsonl").read_bytes().splitlines()))

    def test_raw_to_scores(self):
        summary = verify(self.history)
        self.assertEqual(summary, json.loads((self.root / "summary.json").read_bytes()))
        self.assertTrue(summary["integrity_qualified"])
        self.assertFalse(summary["gain_claim"])
        self.assertEqual(summary["matched_pairs"]["selected"]["cold"]["lost_correct"], 1)

    def test_mutation_fails_closed(self):
        for change in ("content", "removed", "cancellation", "order", "coverage", "selection",
                       "no_controls", "worker_loss", "host_gap", "cache", "unstable"):
            data = deepcopy(self.history)
            test = next(r for r in data if r.get("stage") == "test")
            cold = test["phases"][0]
            if change == "no_controls":
                next(r for r in data if "direct_integrity" in r).update(passed=False, results=[])
            elif change == "worker_loss":
                test["failure"] = "worker exit"
            elif change == "host_gap":
                cold["host_ms"]["n"] = 0
            elif change == "cache":
                cold["rows"][0]["cached_tokens"] = 999999
            elif change == "unstable":
                data[-1]["verified_end"] = False
            elif change == "content":
                cold["rows"][0]["answer"][0] += "changed"
            elif change == "removed":
                cold["rows"].pop()
            elif change == "order":
                test["index"] += 1
            elif change == "coverage":
                cold["rss_samples"] = 1
            elif change == "cancellation":
                next(r for r in data if "direct_integrity" in r)["results"][0]["actual"]["sha256"] = "changed"
            elif change == "selection":
                next(r for r in data if "finalists" in r)["comparisons"]["selected"].reverse()
            with self.subTest(case=change), self.assertRaises(ValueError):
                verify(data)
