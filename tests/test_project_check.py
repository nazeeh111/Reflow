"""Test the actual model-free CLI and the event grader without starting a model."""
import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

from research import project_check as p


class PlannerProject(unittest.TestCase):
    def test_real_planner_under_an_empty_profile_at_requested_concurrency(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            original=p.prepare(root)
            for n in p.SLOTS:
                context=4097
                cmd=p.command(context,n)
                stdout=subprocess.check_output([sys.executable,*cmd[1:]],text=True,cwd=root)
                plan=json.loads(stdout)
                self.assertEqual(plan["kv"],53_477_376*n)
                self.assertTrue(p.matches_plan(plan,context,n))
                self.assertFalse(p.matches_plan(dict(plan,kv=float(plan["kv"])),context,n))
                self.assertEqual(p.files(root),original)
                self.assertNotIn(str(plan["kv"]),p.question(context,n))
            self.assertFalse(list(root.rglob("*.gguf")))

    def test_exact_command_completed_local_plan_and_answer_all_required(self):
        context,n=4097,4
        value=p.expected(context,n)
        command=" ".join(p.command(context,n))
        plan=dict(name=p.TEST_MODEL,engine="magnitude",kind="estimate",
                  sha256=p.CATALOG[p.TEST_MODEL]["sha256"],device="cpu",kv=value,
                  workload=dict(context=context,concurrency=n,prefill=256,reserve=1<<30))
        counts=dict(responses_started=2,responses_completed=2,rejected=0,cancelled=0)
        def item(t,**kw):
            return json.dumps(dict(type="item.completed",item=dict(type=t,**kw)))
        terminal=json.dumps(dict(type="turn.completed"))
        answer=item("agent_message",text=str(value))
        def action(cmd,output=plan):
            return item("command_execution",command=cmd,aggregated_output=json.dumps(output),exit_code=0)
        first=action("/bin/bash -lc '"+command+"'")
        def grade(events,counters=counts):
            outcome=p.observe("\n".join(events),context,n)
            return p.credit(dict(outcome,exit=0),counters,context,n)
        self.assertTrue(grade([first,answer,terminal]))
        for bad in ([answer,terminal],[first,terminal],[answer,first,terminal],[first,first,answer,terminal],
                    [action("echo "+command),answer,terminal],[action("true # "+command),answer,terminal],
                    [action(command+" extra"),answer,terminal],
                    [action(command,dict(plan,kv=value+1)),answer,terminal],
                    [first,item("agent_message",text="kv="+str(value)),terminal]):
            self.assertFalse(grade(bad))
        for change in (dict(responses_started=3),dict(rejected=1),dict(cancelled=1)):
            self.assertFalse(grade([first,answer,terminal],dict(counts,**change)))

    def test_recount_public_disconnected_plans(self):
        root=p.ROOT/"evidence/agent"
        data=list(map(p.strict_json,(root/"codex-project.jsonl").read_bytes().splitlines()))
        report=p.review(data)
        self.assertEqual(report,p.strict_json((root/"codex-project-summary.json").read_bytes()))
        self.assertEqual((report["correct"],report["credits"]),(3,3))
        self.assertEqual([r["expected_kv"] for r in report["rows"]],[37748736,37748736,239075328])
        self.assertEqual([r["responses_completed"] for r in report["rows"]],[2]*3)
        data[3]["result"]["reply_sha256"]="0"*64
        self.assertEqual(p.review(data)["credits"],2)

    def test_provenance_and_resource_limits_change_the_live_exit(self):
        import copy
        path=p.ROOT/"evidence/agent/codex-project.jsonl"
        rows=list(map(p.strict_json,path.read_bytes().splitlines()))
        p.require_live_success(p.review(rows))
        for change in ("deadline","rss","gap","wake","impossible"):
            data=copy.deepcopy(rows)
            r=data[4]["reading"]
            if change=="deadline":
                # Leave a credible 50 ms sample period while crossing 60 s.
                r.update(elapsed_s=61,rss_samples=1100)
                r["host_ms"]["n"]=1216
            elif change=="impossible":
                r["host_ms"]["n"]=1250
            elif change=="rss":
                r["peak_rss"]=(6<<30)+1
            elif change=="gap":
                r["max_rss_gap_s"]=.3
            else:
                r["host_ms"].update(p99=55,max=85)
            report=p.review(data)
            self.assertEqual((report["correct"],report["credits"]),(3,2))
            self.assertEqual(report["rows"][1]["eligible"],change=="deadline")
            with self.assertRaises(SystemExit):
                p.require_live_success(report)
        cfg=rows[0]["configuration"]
        del cfg["files"]["reflow/engine.py"]
        rows[0]["id"]=p.identity(cfg)
        with self.assertRaisesRegex(ValueError,"source manifest"):
            p.review(rows)

    def test_new_ticket_and_planner_results_retain_every_failed_attempt(self):
        from hashlib import sha256
        from research import application
        root=Path(__file__).resolve().parents[1]/"evidence"
        receipts=json.loads((root/"qualification/release-agents.json").read_bytes())
        index=json.loads((root/"runs.json").read_bytes())
        files=[f"agent/release-check-{s}.jsonl" for s in "abc"]+["agent/planner-recheck.jsonl"]
        self.assertEqual(set(receipts),set(files))
        tickets=[]
        revision="859dc08bb650f3d0fefe077ef7372000f845a7c8"
        for path,run,outcome in zip(files,[49421455588,49421505649,49421555593,49421607665],
                                    ["success","success","failure","failure"],strict=True):
            entry=receipts[path]["original"]
            raw=(root/path).read_bytes()
            self.assertEqual((entry["revision"],entry["run"],entry["attempt"],entry["outcome"]),
                             (revision,run,1,outcome))
            self.assertEqual(sha256(raw).hexdigest(),entry["sha256"])
            self.assertEqual(index[path],{k:entry[k] for k in ("job","run","revision","records","sha256","outcome")}
                             |{"artifact":entry["file"]})
            rows=list(map(p.strict_json,raw.splitlines()))
            self.assertEqual(len(rows),entry["records"])
            if path==files[-1]:
                self.assertEqual(receipts[path]["verification"],49430799497)
                report=p.review(rows)
                self.assertEqual(report,json.loads((root/"agent/planner-recheck-summary.json").read_bytes()))
                self.assertEqual((report["correct"],report["credits"]),(3,0))
                self.assertEqual([v["expected_kv"] for v in report["rows"]],[47185920,157286400,176160768])
                for budget,r in zip(p.BUDGET,report["rows"]):
                    self.assertTrue(r["eligible"] and r["correct"] and r["elapsed_s"]>budget)
                    self.assertEqual((r["responses_completed"],r["rejected"],r["cancelled"]),(2,0,0))
            else:
                self.assertEqual(receipts[path]["verification"],49429590786)
                report=application.agent(rows)
                self.assertEqual(report["passed_checks"],12)
                self.assertEqual([r["observed_cancellations"] for r in rows if r.get("test")=="cancel"],[1]*3)
                [task]=[r for r in rows if r.get("test")=="disconnected-codex"]
                self.assertEqual(task["task"],"ticket-and-sum")
                self.assertFalse(task["guided_command"])
                self.assertTrue(task["file_unchanged"] and task["file_observed"] and task["worker_unchanged"])
                self.assertEqual(task["worker_sha256"],p.WORKER)
                self.assertEqual(task["correct"],outcome=="success")
                tickets.append(task)
        self.assertEqual(len({t["input_sha256"] for t in tickets}),3)
        self.assertEqual([t["responses_completed"] for t in tickets],[2,2,9])
        self.assertEqual([t["tool_executions"] for t in tickets],[1,1,6])
        self.assertEqual([t["answer_correct"] for t in tickets],[True,True,False])
