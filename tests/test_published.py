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
