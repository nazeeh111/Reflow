import json
import queue
import unittest
from unittest.mock import MagicMock

from research.measure import paired_interval, summarize
from research.replay_cpu import Probe, preserve, workload, trial
from research.analyze import analyze


class ReplayTests(unittest.TestCase):
    def test_worker_timeout_kills_stall(self):
        p = Probe.__new__(Probe)
        p.lines = queue.Queue()
        p.timeout = 0.002
        p.child = MagicMock()
        with self.assertRaises(TimeoutError):
            p.read()
        p.child.kill.assert_called_once()

    def test_worker_exit_preserves_completed_and_pending(self):
        tasks = workload(42)
        rows = [{"name": "sum", "status": "complete", "correct": True}]
        result = preserve(rows, {"json": 5}, tasks, 711, "worker_exit")
        self.assertEqual(len(result), len(tasks))
        self.assertEqual(sum(r["correct"] for r in result), 1)
        self.assertEqual(next(r["queue_ms"] for r in result if r["name"] == "json"), 5)
        self.assertEqual(next(r["latency_ms"] for r in result if r["name"] == "related"), 591)

    def test_no_credit_for_unknown_or_over_budget_resource(self):
        rows = [dict(correct=True, status="complete", tokens=1, latency_ms=80, budget_ms=90, queue_ms=10),
                dict(correct=False, status="rejected", tokens=0, latency_ms=90, budget_ms=10, queue_ms=90)]
        for rss, times, credit in ((5, [5], 1), (None, [5], 0), (50, [5], 0), (5, [11], 0), (5, [], 0)):
            pulse = MagicMock(delay=times)
            metric = summarize(rows, 1, pulse, rss, 10, 10)
            self.assertEqual(metric["credited"], credit)
            self.assertEqual(metric["rejected"], 1)
            self.assertEqual(metric["arrivals"], 2)

    def test_seed_and_intervals(self):
        self.assertEqual(workload(7), workload(7))
        self.assertNotEqual(workload(12), workload(7))
        self.assertEqual(paired_interval([2, 2, 2, 2, 2]), [2, 2])
        self.assertIsNone(paired_interval([4]))
