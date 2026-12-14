"""Mutation controls for the CPU analyzer. No inference or worker launch."""
import hashlib
import json
import unittest
from copy import deepcopy
from pathlib import Path

from research.analyze import analyze, unique_fields
from research.measure import identity

DATA = Path(__file__).resolve().parents[1] / "evidence/mac"


def ledger(name):
    return list(map(json.loads, (DATA / f"{name}.jsonl").read_bytes().splitlines()))


class CPUContract(unittest.TestCase):
    def test_recompute_both_phase_summaries(self):
        history = ledger("candidate")
        for phase in ("cold", "warm"):
            for key in ("tasks", "arrivals", "failures", "correct", "on_time", "credited", "late",
                        "rejected", "tasks_per_sec", "correct_on_time_per_sec", "output_tokens_per_sec",
                        "queue_ms", "first_token_ms", "inter_token_ms", "latency_ms"):
                altered = deepcopy(history)
                s = next(r["summary"] for r in altered if r.get("phase") == phase)
                if isinstance(s[key], dict):
                    s[key]["p95"] = -1
                else:
                    s[key] += 1
                with self.subTest(phase=phase, field=key), self.assertRaises(ValueError):
                    analyze(altered)

    def test_impossible_timings_reuse_and_controls(self):
        history = ledger("candidate")
        for field in ("integrity", "greedy_equal", "fingerprint_equal"):
            altered = deepcopy(history)
            altered[1][field] = False
            with self.assertRaises(ValueError):
                analyze(altered)
        for change in (
            lambda t: t.update(load_ms=-1),
            lambda t: t.update(intended_reuse=False),
            lambda t: t["rows"][0].update(status="lost"),
            lambda t: t["rows"][0].update(itl_ms=[-1]),
            lambda t: t["rows"][0].update(previous="sum"),
            lambda t: t["rows"][0].update(tokens=True),
            lambda t: t["summary"].update(wall_seconds=0),
            lambda t: t["summary"].update(wall_seconds=float("inf")),
            lambda t: t["summary"]["host_wake_delay_ms"].update(n=0),
            lambda t: t["summary"]["host_wake_delay_ms"].update(p99=-1),
        ):
            altered = deepcopy(history)
            change(next(t for t in altered if t.get("phase") == "cold"))
            with self.assertRaises(ValueError):
                analyze(altered)
        warm = next(t for t in history if t.get("phase") == "warm")
        warm["summary"]["peak_worker_rss_bytes"] -= 1
        with self.assertRaisesRegex(ValueError, "lifetime RSS"):
            analyze(history)

    def test_missing_timer_samples_disqualify_without_losing_arrivals(self):
        history = ledger("candidate")
        phase = next(r for r in history if r.get("phase") == "cold")
        summary = phase["summary"]
        summary["host_wake_delay_ms"] = dict.fromkeys(summary["host_wake_delay_ms"])
        summary["host_wake_delay_ms"]["n"] = 0
        summary.update(eligible=False, credited=0, correct_on_time_per_sec=0)
        result = analyze(history)
        self.assertEqual(result["arrivals_including_interruption"], 10)
        self.assertEqual(result["phases"]["cold"]["split/prefix"]["valid_runs"], 0)

    def test_orphan_scoring_is_checked_even_with_updated_prefix(self):
        history = ledger("replay")
        index = next(i for i, r in enumerate(history) if r.get("interruption", {}).get("unpaired_cold"))
        gap = history[index]["interruption"]
        orphan = gap["unpaired_cold"]
        orphan["summary"]["credited"] += 5
        rows = [*history[:index], orphan]
        encoded = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)
        gap["partial_sha256"] = hashlib.sha256(encoded.encode()).hexdigest()
        with self.assertRaisesRegex(ValueError, "credited"):
            analyze(history)

    def test_frozen_setup_and_record_order(self):
        for patch in ({"budgets": {"rss_limit": 1 << 42, "delay_limit": 150}},
                      {"context": 4096}, {"policies": {"prefix": [2, True, 64]}}):
            history = ledger("candidate")
            history[0]["configuration"].update(patch)
            history[0]["id"] = identity(history[0]["configuration"])
            with self.assertRaisesRegex(ValueError, "configuration"):
                analyze(history)
        history = ledger("candidate")
        history.insert(-1, {"preparation_seconds": 0})
        with self.assertRaises(ValueError):
            analyze(history)
        with self.assertRaises(ValueError):
            json.loads('{"correct": true, "correct": false}', object_pairs_hook=unique_fields)
