from copy import deepcopy
import json
from pathlib import Path
import unittest

from research.analyze import analyze


class PublicLedger(unittest.TestCase):
    def test_interrupted_pairs_and_scores(self):
        folder = Path(__file__).resolve().parents[1] / "evidence/mac"
        history = list(map(json.loads, (folder / "replay.jsonl").read_text().splitlines()))
        summary = analyze(history)
        self.assertEqual(summary, json.loads((folder / "summary.json").read_bytes()))
        self.assertFalse(summary["gains_claimed"])
        warm = summary["phases"]["warm"]["split/serial"]
        self.assertEqual((warm["first_attempt_correct"], warm["first_attempt_credited"]), (9, 3))
        self.assertEqual((warm["correct"], warm["credited"]), (11, 4))
        self.assertEqual(summary["phases"]["cold"]["split/chunked"]["first_attempt_correct"], 4)
        self.assertEqual(summary["arrivals_including_interruption"], 215)
        self.assertEqual((summary["unobserved_at_interruption"], summary["unpaired_arrivals"]), (10, 5))
        for category in ("prefix", "orphan", "interrupted"):
            broken = deepcopy(history)
            fail = [x["interruption"] for x in broken if "interruption" in x]
            if category == "prefix":
                fail[0]["partial_sha256"] = "bad"
            elif category == "orphan":
                fail[1]["unpaired_cold"]["rows"][0]["correct"] = "tampered"
            else:
                fail[1]["unobserved_arrivals"].pop()
            with self.assertRaises(ValueError):
                analyze(broken)
