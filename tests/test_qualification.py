"""Allowlisted release facts. No raw transcripts or arbitrary jobs."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import qualification as q


class Evidence(unittest.TestCase):
    def test_only_sanitized_install_facts(self):
        path=Path(__file__).resolve().parents[1]/"evidence/qualification/linux-panels.json"
        sample=json.loads(path.read_bytes())["jobs"][0]
        doc=q.facts(sample["observations"])
        self.assertEqual(sum(s.startswith("Installed pass ") for s in doc),108)
        self.assertEqual(sum(s.startswith("Installed interruption ") for s in doc),6)
        self.assertEqual(sum(s.startswith("Preflight ") for s in doc),3)
        self.assertEqual(sum(s.startswith("Installed outcomes ") for s in doc),9)
        self.assertFalse(any(s.startswith("Installed CPU ") for s in doc))
        self.assertTrue(any(s.startswith("DESKTOP_LIVE ") for s in doc))
        self.assertEqual(q.facts(["unknown","Preflight personal task","Installed pass qwen3-06b chat unknown",
                                  "Installed worker linux qwen3-06b llama 8 custom text"]),[])

    def test_reject_extra_desktop_fields_and_nested_text(self):
        ui=dict(weights="0"*64,worker="1"*64,model="checked",platform="win32",profile_undone=True,
                structured=dict(attempts=3,correct=0,p50_accepted_ms=None))
        self.assertEqual(len(q.facts(["DESKTOP_LIVE "+json.dumps(ui)])),1)
        for change in (dict(unknown=3),dict(structured=dict(data="personal")),dict(worker="wrong")):
            with self.assertRaises(ValueError):
                q.facts(["DESKTOP_LIVE "+json.dumps(dict(ui,**change))])

    def test_exact_actions_and_first_attempt_only(self):
        sha="4"*40
        source=dict(head_repository=dict(full_name="nazeeh111/Reflow"),head_sha=sha,run_attempt=1,id=523,
                    event="workflow_dispatch",status="completed",conclusion="success",path=".github/workflows/native.yml")
        jobs=dict(jobs=[dict(run_id=523,head_sha=sha,id=420,run_attempt=1,status="completed",conclusion="success")])
        with tempfile.TemporaryDirectory() as tmp, patch.object(q,"job_log",return_value=["OK"]):
            with patch.object(q,"github",side_effect=[json.dumps(source),json.dumps(jobs)]):
                q.summarize(523,sha,Path(tmp))
                self.assertEqual(json.loads((Path(tmp)/"run-523.json").read_bytes())["jobs"][0]["facts"],["OK"])
            for changed in [dict(head_sha="a"*40),dict(head_repository=dict(full_name="other/repo")),
                            dict(run_attempt=2),dict(id=199),dict(event="push"),dict(path=".github/workflows/regrade.yml")]:
                with patch.object(q,"github",return_value=json.dumps(dict(source,**changed))), self.assertRaises(ValueError):
                    q.summarize(523,sha,Path(tmp))

    def test_assignments_are_the_original_two_dispatches_at_one_revision(self):
        revision="b"*40
        def run(panel,number):
            return dict(head_sha=revision,id=500+number,event="workflow_dispatch",run_number=number,
                        run_attempt=1,head_repository=dict(full_name="nazeeh111/Reflow"),
                        path=".github/workflows/live.yml",display_title=f"Disconnected guidance-{panel} on qwen35-08b")
        a,b=run("a",44),run("b",45)
        def query(rows):
            return patch.object(q,"github",return_value=json.dumps(dict(total_count=len(rows),workflow_runs=rows)))
        with query([b,a]):
            self.assertEqual(q.assignments(revision),{"a":544,"b":545})
        for rows in ([a,b,run("b",46)],[a,dict(b,run_attempt=2)],[a],[a,run("a",45)],[b,dict(a,head_sha="a"*40)]):
            with query(rows), self.assertRaises(ValueError):
                q.assignments(revision)
