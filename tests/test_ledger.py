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

    def test_clean_recheck_records_interruption_and_integrity(self):
        folder = Path(__file__).resolve().parents[1] / "evidence/mac"
        rows = list(map(json.loads,(folder / "recheck.jsonl").read_bytes().splitlines()))
        stopped = list(map(json.loads,(folder / "recheck-interrupted.jsonl").read_bytes().splitlines()))
        transcript = (folder / "recheck-tests.txt").read_text().splitlines()
        self.assertEqual(transcript[-3:], ["","Ran 115 tests in 640.354s","OK"])
        self.assertEqual(len(transcript[:-3]), 115)
        self.assertEqual(len(set(transcript[:-3])), 115)
        for line in transcript[:-3]:
            self.assertRegex(line,r"^test_[a-z0-9_]+ \(tests\.[a-zA-Z0-9_.]+\) \.\.\. ok$")
        self.assertEqual(stopped, rows[:1])
        self.assertEqual((folder / "recheck-commit").read_text().strip(),
                         "233f58d2807994707e516743a179820a35892b68")
        self.assertEqual(analyze(rows),json.loads((folder / "recheck-summary.json").read_bytes()))
        control = rows[1]
        for field in ("integrity","greedy_equal","fingerprint_equal"):
            self.assertTrue(control[field])
        for field in ("cancel","partial"):
            self.assertGreater(control[field]["kv_before"],0)
            self.assertEqual(control[field]["retained"],0)
        self.assertEqual(control["post_cancel_hits"],[0,0])
        self.assertEqual(control["prefix_tokens"],3)
        self.assertTrue(rows[-1]["identities_stable"])
        self.assertEqual(sum(row["summary"]["credited"] for row in rows if "summary" in row),0)

    def test_candidate_three_real_checks_and_all_late_outcomes(self):
        folder = Path(__file__).resolve().parents[1] / "evidence/mac"
        self.assertEqual((folder/"candidate-commit").read_text().strip(),
                         "482caec6b7310d007214d2b7ccad0651b5c0aaaf")
        transcript = (folder/"candidate-tests.txt").read_text().splitlines()
        self.assertEqual(transcript[-3:], ["","Ran 141 tests in 166.448s","OK"])
        self.assertEqual(len(set(transcript[:-3])),141)
        rows = list(map(json.loads,(folder/"candidate.jsonl").read_bytes().splitlines()))
        self.assertEqual(analyze(rows),json.loads((folder/"candidate-summary.json").read_bytes()))
        checks=[r for r in rows if "integrity" in r]
        self.assertEqual([r["repeat"] for r in checks],[0,1,2])
        for r in checks:
            self.assertTrue(r["integrity"] and r["greedy_equal"] and r["fingerprint_equal"])
            self.assertEqual(r["post_cancel_hits"],[0,0])
            self.assertEqual(r["prefix_tokens"],3)
            self.assertEqual(r["cancel"],dict(kv_before=7,retained=0))
            self.assertEqual(r["partial"],dict(kv_before=2,retained=0))
            for pair in r["checks"].values():
                self.assertEqual(*pair)
        parts=[r["summary"] for r in rows if "phase" in r]
        self.assertEqual([(p["arrivals"],p["correct"],p["credited"],p["rejected"],p["late"])
                          for p in parts],[(5,3,0,0,5)]*2)
        self.assertTrue(rows[-1]["identities_stable"])
