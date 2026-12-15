"""Rehearse a paired study before spending time on real offline Codex tasks."""
from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest

from research import agent_steps as a, project_check as p
from tests.test_release import records
from tools import report


def reading(seconds,submitted=3):
    return dict(elapsed_s=seconds, submitted_s=submitted, finished_s=submitted+seconds,
                profile_s=submitted, wake_sum_ms=0, peak_rss=1<<30, rss_complete=True, sampler_error=None,
                max_rss_gap_s=.10, rss_samples=seconds*10+2,
                host_ms=dict(n=seconds*20,min=0,p50=0,p95=0,p99=0,max=0))


def rows(panel="a"):
    cfg=dict(a.SPEC, panel=panel, revision="9"*40, hardware="cpu", available=2, cpus=4,
             run=41+int(panel=="b"), attempt=1)
    cache=dict(count=1,bytes=35,sha256="7"*64)
    data=[dict(configuration=cfg,id=a.identity(cfg))]
    for step in a.STEPS:
        data.append(dict(preparation=step,ready_s=3,worker_s=2,seconds=9,session_hash=a.identity(step),
                         checks=records()["qwen35-08b/magnitude"]["integrity"]))
    schedule=a.draw(45,panel)
    data.append(dict(draw=schedule,seed=45,calibrated=cache))
    for g in schedule:
        for step in g["order"]:
            tag=[g["index"],step]
            data.append(dict(launch=tag,ready_s=3,worker_s=2,session_hash=a.identity(tag),initial=dict(cache)))
            for n,task in enumerate(g["tasks"]):
                args=task["context"],task["slots"]
                action=dict(command_sha256=a.identity(p.command(*args)),success=True,observed_kv=p.expected(*args))
                result=dict(exit=0,finished=True,actions=[action],final_after=1,reply_sha256=p.sha(str(p.expected(*args))))
                counters=dict(responses_started=2,responses_completed=2,rejected=0,cancelled=0)
                data.append(dict(task=tag+[n],request=dict(task),result=result,counters=counters,verified=True,
                                 reading=reading([91 if step==256 else 89,60,58][n],[3,94,154][n])))
            data.append(dict(drained=tag,final=dict(cache),wall_s=216))
    return data+[dict(verified_end=True)]


def encode(data):
    return b"".join((json.dumps(x,sort_keys=True,separators=(",",":"))+"\n").encode() for x in data)


class PlannerSteps(unittest.TestCase):
    def test_first_two_jobs_failed_before_any_submission(self):
        from research.measure import file_hash
        path=Path(__file__).resolve().parents[1]/"evidence/qualification/codex-steps-startup.json"
        self.assertEqual(file_hash(path),"7611da407f2f42a4f19a72b0ed28b9916f326463c68a9f610665de77c7adc322")
        data=a.strict_json(path.read_bytes())
        self.assertEqual((data["submitted"],data["unstarted"],data["planned"]),(0,72,72))
        self.assertFalse(data["qualified"] or data["serving_gain"])
        for panel,rid in zip("ab",[49447479894,49448234902],strict=True):
            check=data["checks"][panel]
            self.assertEqual((check["run"],check["attempt"],check["outcome"]),(rid,1,"failure"))
            self.assertEqual(check["test"],data["checks"]["client"]["test"])
            self.assertEqual((check["planner_bytes"],check["planner_headers"],check["unstarted"]),(0,0,36))
            self.assertRegex(check["digest"],"^sha256:[a-f0-9]{64}$")

    def test_prior_and_other_panel_excluded(self):
        for seed in [0,1,45,144,2**63-1]:
            contexts={x for x,_ in a.EARLIER}
            values={p.expected(*job) for job in a.EARLIER}
            for panel in "ab":
                for g in a.draw(seed,panel):
                    self.assertEqual([t["slots"] for t in g["tasks"]],list(p.SLOTS))
                    for t in g["tasks"]:
                        c,s=t["context"],t["slots"]
                        self.assertNotIn(c,contexts)
                        self.assertNotIn(p.expected(c,s),values)
                        contexts.add(c)
                        values.add(p.expected(c,s))

    def test_pair_clock_and_startup_sensitivity(self):
        study=rows()
        result=a.score(study)
        self.assertTrue(result["qualified"])
        self.assertFalse(result["serving_gain"])
        self.assertEqual(result["delta"],[1]*6)
        self.assertEqual(result["paired_97_5"],[1,1])
        self.assertEqual(result["metrics"]["256"]["credit"],12)
        self.assertEqual(result["metrics"]["512"]["credit"],18)
        self.assertEqual(result["metrics"]["512"]["with_launch"],12)
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"codex-steps.jsonl"
            f.write_bytes(encode(study))
            out=io.StringIO()
            report.render(f.parent,out)
            self.assertIn("END_LEDGER codex-steps.jsonl 65",out.getvalue())

    def test_identity_order_and_clocks(self):
        for index,changes in ((1,dict(session_hash=a.identity(512))),
                              (4,dict(launch=[0,512])),(6,dict(task=[0,256,0])),
                              (6,dict(verified=False)),(8,dict(wall_s=200)),
                              (9,dict(initial={})),(10,dict(reading=reading(0))),
                              (11,dict(request=rows()[10]["request"])),(-1,dict(verified_end=False))):
            study=rows()
            study[index].update(changes)
            with self.subTest(index=index), self.assertRaises(ValueError):
                a.score(study)
        study=rows()
        study[0]["configuration"]["files"]="4"*64
        study[0]["id"]=a.identity(study[0]["configuration"])
        with self.assertRaises(ValueError):
            a.score(study)
        study=rows()
        study[1]["checks"]["rows"][0]["cancellations"]=0
        with self.assertRaises((ValueError,RuntimeError)):
            a.score(study)

    def test_veto_displacements_failures_and_missing_samples(self):
        for field,changes in (("counters",dict(rejected=1)),("counters",dict(cancelled=1)),
                             ("result",dict(exit=1)),("result",dict(reply_sha256=p.sha("wrong"))),
                             ("reading",dict(rss_complete=False)),("reading",dict(rss_samples=1)),
                             ("reading",dict(peak_rss=(6<<30)+1))):
            study=rows()
            study[11][field].update(changes)
            with self.subTest(changes=changes):
                result=a.score(study)
                self.assertFalse(result["qualified"])
                self.assertEqual(result["lost"],1)
                self.assertEqual(result["offers"],36)
        study=rows()
        study[8]["final"]["count"]+=1
        self.assertFalse(a.score(study)["qualified"])
        study=rows()[:6]
        study.append(dict(stopped="task",exception="TimeoutError",recorded=1,remaining=35,elapsed_s=198))
        self.assertFalse(a.score(study)["qualified"])
        study[-1]["remaining"]=0
        with self.assertRaises(ValueError):
            a.score(study)

    def test_setup_lag_starts_at_readiness(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from contextlib import nullcontext
        tree=SimpleNamespace(values=[(0,1<<30)],coverage=lambda:dict(rss_samples=912,rss_complete=True,
                             sampler_error=None,max_rss_gap_s=.1))
        timer=SimpleNamespace(delay=[0]*1820)
        with patch.object(a,"Pulse",return_value=nullcontext(timer)), \
             patch.object(p,"TreeRSS",return_value=nullcontext(tree)), \
             patch.object(a,"time",SimpleNamespace(perf_counter=lambda:194)):
            with a.Window() as window:
                window.begin(123,103)
                clock=window.finish(100,105)
        self.assertEqual(clock["elapsed_s"],91)
        self.assertEqual(clock["finished_s"]-clock["profile_s"],89)
        study=rows()
        study[10]["reading"]=clock
        report=a.score(study)
        self.assertEqual(report["metrics"]["512"]["eligible"],18)
        self.assertEqual(report["metrics"]["512"]["credit"],17)
        clock.update(submitted_s=5,elapsed_s=89)
        with self.assertRaises(ValueError):
            a.score(study)

    def test_impossible_delay_total_and_failed_work_rates(self):
        study=rows()
        for row in study:
            if "task" not in row:
                continue
            r=row["reading"]
            n=r["host_ms"]["n"]
            r["host_ms"]=dict(n=n,min=40,p50=40,p95=40,p99=40,max=40)
            r["wake_sum_ms"]=n*40
        report=a.score(study)
        self.assertFalse(report["qualified"])
        self.assertTrue(all(x["eligible"]==0 for x in report["metrics"].values()))
        for row in study:
            if "task" in row:
                row["result"]=dict(error="TimeoutExpired")
        for r in a.score(study)["metrics"].values():
            self.assertGreater(r["offers_per_s"],0)
            self.assertEqual(r["completed_per_s"],0)
            self.assertEqual(r["credited_per_s"],0)

    def test_only_frozen_first_dispatches_and_verified_bytes(self):
        import hashlib
        sets=[rows(p) for p in "ab"]
        raw=list(map(encode,sets))
        dispatch=dict(revision="9"*40,assignments={"a":41,"b":42})
        proof=dict(revision="9"*40,review=39,source="2"*40,receipts=[])
        for i,panel in enumerate("ab"):
            proof["receipts"].append(dict(**dispatch,archive="disconnected-qwen35-4b-codex-steps-"+panel,
                    job=50+i,id=31+i,attempt=1,run=41+i,bytes=21,digest="sha256:"+"7"*64,outcome="success",
                    file="codex-steps.jsonl",sha256=hashlib.sha256(raw[i]).hexdigest(),records=65))
        result=a.compare(sets,raw=raw,dispatch=dispatch,records=proof)
        self.assertTrue(result["both_passed"])
        self.assertFalse(result["default_change"])
        self.assertFalse(result["serving_gain"])
        with self.assertRaises(ValueError):
            a.compare(sets,raw=raw[::-1],dispatch=dispatch,records=proof)
        for change in (dict(attempt=2),dict(job=51),dict(id=32),dict(run=53),dict(sha256="a"*64)):
            first,second=proof["receipts"]
            with self.subTest(change=change), self.assertRaises(ValueError):
                a.compare(sets,raw=raw,dispatch=dispatch,
                          records=dict(proof,receipts=[dict(first,**change),second]))
        # An internally consistent second job with a different calibration
        # remains in the results, even though it vetoes the combined decision.
        for row in sets[1]:
            for field in ("calibrated","initial","final"):
                if field in row:
                    row[field]["sha256"]="8"*64
        raw[1]=encode(sets[1])
        proof["receipts"][1]["sha256"]=hashlib.sha256(raw[1]).hexdigest()
        result=a.compare(sets,raw=raw,dispatch=dispatch,records=proof)
        self.assertTrue(all(r["qualified"] for r in result["panels"]))
        self.assertFalse(result["same_inventory"])
        self.assertFalse(result["both_passed"])
