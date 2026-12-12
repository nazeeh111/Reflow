import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from reflow.cli import describe
from reflow.engine import launch, check_tuning
from reflow.models import token
from reflow.plan import Workload


class Tuning(unittest.TestCase):
    def test_cache_and_worker_identity(self):
        with tempfile.TemporaryDirectory() as t, patch("reflow.engine.executable", return_value="engine"):
            home = Path(t)
            token(home)
            spec = {"engine": "magnitude", "name": "local"}
            def argv(value):
                return launch(home, spec, Workload(), "cpu", home / "server.key", 4200,
                              tuning_seconds=value)[0]
            old, short = argv(None), argv(2)
            self.assertNotIn("--tuning-budget", old)
            self.assertEqual(short[short.index("--tuning-budget")+1], "2")
            self.assertNotEqual(old[old.index("--cache-dir")+1], short[short.index("--cache-dir")+1])
            self.assertEqual(describe(home, "qwen35-08b", Workload(), "cpu", ram=8<<30,
                                      tuning_seconds=2)["tuning_seconds"], 2)
            with self.assertRaises(ValueError):
                describe(home, "qwen3-06b", Workload(), "cpu", tuning_seconds=2)
        for bad in [0, -1, True, 301, float("inf")]:
            with self.assertRaises(ValueError):
                check_tuning("magnitude", bad)

    def test_startup_plan_is_counterbalanced_and_distinct(self):
        from research.startup import schedule, plan, VARIANTS, COLD_ALLOWANCE
        from research.paired import jobs
        self.assertEqual(set(plan(3)), set(VARIANTS))
        self.assertEqual(plan(0), plan(1)[::-1])
        cold, warm = schedule(99, "same", True), schedule(99, "same", False)
        self.assertEqual(len(cold), 8)
        for x, y, z in zip(cold, warm, jobs(99, "same")):
            self.assertEqual(x["body"], y["body"])
            self.assertEqual(x["budget_ms"], y["budget_ms"] + COLD_ALLOWANCE)
            self.assertNotEqual(x["body"], z["body"])

    def test_cold_load_does_not_consume_read_timeout(self):
        from research.paired import phase
        import time
        arrival = time.perf_counter() - 200
        observed = []
        def fake(port, key, job, original, ready):
            observed.append((original, ready))
            return dict(correct=True, status="complete", output_tokens=2, first_ms=201000,
                        e2e_ms=202000, budget_ms=132000, dispatch_wait_ms=200000, stream_gaps_ms=[])
        with patch("research.paired.request", side_effect=fake), patch("research.paired.group_rss", return_value=1):
            result = phase("cold", [dict(id=1)], 99, 9900, "local", arrival=arrival)
        self.assertEqual(observed[0][0], arrival)
        self.assertGreaterEqual(observed[0][1]-arrival, 200)
        self.assertEqual((result["correct"], result["late"], result["credited"]), (1,1,0))

    def test_startup_resource_gap_disqualifies(self):
        from research.paired import RSS
        from research.startup import gate
        from research.measure import Pulse
        monitor = RSS(1)
        monitor.values = [(1, 10), (1.5, 10)]
        pulse = Pulse()
        pulse.delay = [0.1, 0.3]
        data = {"eligible": True, "credited": 3, "goodput_s": .1}
        gate(data, monitor, pulse)
        self.assertFalse(data["eligible"])
        self.assertEqual(data["credited"], 0)

    def test_real_launch_credits_require_arrival_clock_and_coverage(self):
        import json
        from research.startup import analyze
        folder = Path(__file__).resolve().parents[1] / "evidence" / "serving"
        rows = list(map(json.loads, (folder / "startup.jsonl").read_bytes().splitlines()))
        result = analyze(rows)
        self.assertEqual(result, json.loads((folder / "startup-summary.json").read_bytes()))
        self.assertEqual(result["groups"]["reflow-2"]["cold"]["credited"], 31)
        self.assertEqual(result["groups"]["reflow-60"]["cold"]["credited"], 24)
        obs = rows[2]
        obs["startup_and_cold"]["rss_complete"] = False
        with self.assertRaises(ValueError):
            analyze(rows)
        obs["startup_and_cold"]["rss_complete"] = True
        phase = obs["phases"][0]
        phase["rows"][0]["dispatch_wait_ms"] = 0
        with self.assertRaisesRegex(ValueError, "arrival clock"):
            analyze(rows)

    def test_first_launch_timeouts_retained_as_failures(self):
        import json
        from research.startup import analyze
        path = Path(__file__).resolve().parents[1] / "evidence/serving/startup-initial.jsonl"
        rows = list(map(json.loads, path.read_bytes().splitlines()))
        result = analyze(rows)
        self.assertEqual(sum(v["cold"]["failures"] for v in result["groups"].values()), 160)
