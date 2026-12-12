import json
from pathlib import Path
import tempfile
import unittest

from research.application import agent
from research.receipts import check, ROOT


class PublishedEvidence(unittest.TestCase):
    def test_raw_records_match_job_digests(self):
        summary = check()
        self.assertGreaterEqual(summary["ledgers"],33)
        self.assertGreaterEqual(summary["retained_failed_jobs"],13)
        index = json.loads((ROOT/"runs.json").read_bytes())
        page = (ROOT/"README.md").read_text()
        for k,v in index.items():
            self.assertIn(f"]({k})",page)
            self.assertIn(f'/runs/{v["run"]}/job/{v["job"]}',page)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest/"agent").mkdir()
            name = "agent/codex-check.jsonl"
            (dest/"runs.json").write_text(json.dumps({name:index[name]}))
            (dest/name).write_bytes((ROOT/name).read_bytes()+b"\n")
            with self.assertRaises(ValueError):
                check(dest)

    def test_frozen_agent_runs_include_failed_task(self):
        inputs, commits, workers, binaries = set(),set(),set(),set()
        grades = []
        for index in range(1,4):
            data = list(map(json.loads,(ROOT/f"agent/qwen35-4b-confirm-{index}.jsonl").read_bytes().splitlines()))
            result = agent(data)
            self.assertEqual(result["passed_checks"],12)
            self.assertEqual([v["observed_cancellations"] for v in data if v.get("test")=="cancel"],[1]*3)
            answer = data[-2]
            grades.append(answer["correct"])
            self.assertTrue(answer["file_observed"] and answer["file_unchanged"] and answer["worker_unchanged"])
            self.assertEqual(answer["evidence_version"],3)
            self.assertGreaterEqual(answer["responses_completed"],2)
            self.assertEqual(answer["network"],"Linux loopback only")
            commits.add(data[0]["runner_commit"])
            inputs.add(answer["input_sha256"])
            workers.add(answer["worker_sha256"])
            binaries.add(answer["codex_sha256"])
        self.assertEqual(grades,[False,True,True])
        self.assertEqual((len(commits),len(workers),len(binaries),len(inputs)),(1,1,1,3))

    def test_candidate_repeats_preserve_first_failed_exercise(self):
        rows = [list(map(json.loads,(ROOT/f"agent/qwen35-4b-candidate-{i}.jsonl").read_bytes().splitlines()))
                for i in range(1,4)]
        self.assertEqual({d[0]["runner_commit"] for d in rows},{"482caec6b7310d007214d2b7ccad0651b5c0aaaf"})
        self.assertEqual([agent(d)["passed_checks"] for d in rows],[12,12,12])
        self.assertEqual([agent(d)["correct"] for d in rows],[0,1,1])
        self.assertEqual([r["observed_cancellations"] for d in rows for r in d if r.get("test")=="cancel"],[1]*9)
        for k in ("weights_sha256","worker_sha256","codex_sha256"):
            self.assertEqual(len({d[-2][k] for d in rows}),1)
        self.assertEqual(len({d[-2]["input_sha256"] for d in rows}),3)
        for d in rows:
            r=d[-2]
            self.assertEqual(r["task"],"ticket-and-sum")
            self.assertTrue(r["file_observed"] and r["file_unchanged"] and r["worker_unchanged"])
            self.assertEqual((r["responses_completed"],r["responses_started"]),(2,2))
