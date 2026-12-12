from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from reflow.models import Library, digest
from research.paired import RSS, analysis, jobs, new_workload
from research.measure import identity
from tests.test_store import fixture
from tools.offline_codex import exercise


class Sampling(unittest.TestCase):
    def test_incomplete_coverage(self):
        for samples, valid in (([(1, 2)], False), ([(1, 2), (1.02, 0)], False),
                               ([(1, 1), (1.5, 2)], False), ([(1, 2), (1.05, 3)], True)):
            monitor = RSS(123)
            monitor.values = samples
            self.assertEqual(monitor.coverage()["rss_complete"], valid)
        with patch("research.paired.group_rss", side_effect=[2, PermissionError()]):
            with RSS(123) as monitor:
                pass
        self.assertFalse(monitor.coverage()["rss_complete"])
        self.assertEqual(monitor.error, "PermissionError")

    def test_sampler_shutdown_preserves_first_fault(self):
        monitor = RSS(123)
        with patch("research.paired.group_rss", side_effect=[1, PermissionError(), RuntimeError()]) as sample:
            monitor.sample()
            monitor.sample()
            monitor.sample()
            self.assertEqual(sample.call_count, 2)
            self.assertEqual(monitor.coverage()["sampler_error"], "PermissionError")
            self.assertFalse(monitor.coverage()["rss_complete"])

    def test_matching_control_is_independent_of_winner(self):
        config = dict(rounds=1, model="local", max_rss=100, max_delay=50, max_rss_gap=.25)
        arms = ["stock128", "tuned", "stock256", "reflow256"]
        data = [{"configuration": config, "id": identity(config)},
                {"finalists": arms, "tuning_seconds": 10,
                 "comparisons": {"selected": arms[:2], "fixed": arms[2:]}}]
        seen = {identity(j["body"]) for i in (3100, 3101) for j in jobs(i, "local")}
        previous = len(seen)
        seed, requests = new_workload("local", seen)
        self.assertEqual(len(seen), previous + len(requests))
        data.append({"held_out": seed, "jobs": requests})
        for arm, points in zip(arms, (5, 6, 2, 2)):
            rows = [{"id": j["id"], "budget_ms": j["budget_ms"], "status": "complete",
                     "correct": i < points, "output_hash": "a", "input_tokens": 4, "e2e_ms": 4}
                    for i, j in enumerate(requests)]
            phase = dict(rows=rows, correct=points, credited=points, peak_rss=8, eligible=True, host_ms={"p99": 2},
                         rss_complete=True, max_rss_gap_s=.1, elapsed_s=1, failed=8-points, rejected=0)
            data.append(dict(stage="test", name=arm, index=0, startup_s=.1, workload_id=identity(requests),
                             failure=None, phases=[dict(phase, phase=label) for label in ("cold", "warm")]))
        data.append({"verified_end": True})
        report = analysis(data)
        self.assertEqual(report["matched_pairs"]["selected"]["cold"]["credited_deltas"], [1])
        self.assertEqual(report["matched_pairs"]["fixed"]["cold"]["credited_deltas"], [0])
        self.assertFalse(report["integrity_qualified"])
        data[3]["phases"][0]["rss_complete"] = False
        with self.assertRaises(ValueError):
            analysis(data)

    def test_sum_must_follow_the_file_read_in_a_separate_command(self):
        from tools.offline_codex import sum_after_read
        first = "ticket=abc123\nred=1940\nblue=5\n"
        self.assertTrue(sum_after_read([first, "1945\n"], "abc123", 1940))
        self.assertTrue(sum_after_read(["ticket=abc123", "1940", "1945"], "abc123", 1940))
        for outputs in (["1945", first], [first+"1945"], [first, "19450"],
                        [first, "1945 1946"], ["ticket=abc123", "1945"], [first, "1944"]):
            self.assertFalse(sum_after_read(outputs, "abc123", 1940))

    def test_file_evidence_follows_task(self):
        from tools.offline_codex import file_evidence
        self.assertTrue(file_evidence(["ticket=d3c420"], "d3c420", 1940, True))
        self.assertFalse(file_evidence(["ticket=d3c420"], "d3c420", 1940, False))
        self.assertTrue(file_evidence(["ticket=d3c420\\nred=1940"], "d3c420", 1940, False))
        self.assertFalse(file_evidence(["red=1940"], "d3c420", 1940, True))
        self.assertFalse(file_evidence([], "d3c420", 1940, True))
        self.assertTrue(file_evidence(["ticket=d3c420", "red=1940"], "d3c420", 1940, False))
        self.assertFalse(file_evidence(["ticket=d3c420", "red=19401"], "d3c420", 1940, False))
        self.assertFalse(file_evidence(["ticket=d3c4201", "red=1940"], "d3c420", 1940, False))

    def test_codex_without_inference_does_not_count(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t)
            model = home / "weight.gguf"
            model.write_bytes(fixture())
            info = Library(home).install("local", "Apache-2.0", digest(model), model)
            state = dict(model="local", sha256=info["sha256"], worker_sha256="1"*64, session="a",
                         counters=dict(responses_started=0, responses_completed=0))
            def synthetic(*args, cwd, **kwargs):
                body = (cwd / "counts.txt").read_text()
                fields = dict(line.split("=") for line in body.splitlines())
                message = fields["ticket"]+"/"+str(int(fields["red"])+5)
                events = [dict(type="command_execution", command="cat counts.txt", exit_code=0, aggregated_output=body),
                          dict(type="agent_message", text=message)]
                return SimpleNamespace(returncode=0, stdout="\n".join(json.dumps(
                    {"type":"item.completed","item":e}) for e in events))
            with patch("tools.offline_codex.isolation", return_value=True), \
                    patch("tools.offline_codex.status_at", return_value=state), \
                    patch("tools.offline_codex.subprocess.run", side_effect=synthetic):
                result = exercise(home, "local", 9527, model, home, trusted_sha256=digest(model))
                self.assertTrue(result["file_observed"] and result["answer_correct"])
                self.assertFalse(result["correct"])
                with self.assertRaises(ValueError):
                    exercise(home, "local", 9527, model, home, trusted_sha256="0"*64)
