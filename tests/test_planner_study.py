"""Recompute both original disconnected panels and reject receipt substitutions."""
from pathlib import Path
import unittest
from copy import deepcopy

from reflow.client import strict_json
from research import agent_steps as step, receipts

ROOT=Path(__file__).resolve().parents[1]/"evidence"
GROUP="codex-steps"


class PublishedPlannerStudy(unittest.TestCase):
    def test_dispatch_readback_before_completion(self):
        from datetime import datetime
        from research.measure import file_hash
        folder=ROOT/"qualification"
        path=folder/"codex-steps-chronology.json"
        self.assertEqual(file_hash(path),"8e06b312f95e11f30211b91db94f178e015a1fa6fc31cc84689a5e0e1e524b35")
        data=strict_json(path.read_bytes())
        dispatch=folder/"codex-steps-dispatch.json"
        self.assertEqual(data["original_sha256"],file_hash(dispatch))
        self.assertEqual(data["assignments"],strict_json(dispatch.read_bytes())["assignments"])
        mark=datetime.fromisoformat(data["written"])
        for run in data["runs"].values():
            self.assertLess(datetime.fromisoformat(run["dispatch_utc"]),mark)
            finished=datetime.fromisoformat(run["offline_step_ended_utc"])
            self.assertLess(mark,finished)
            self.assertLess(finished,datetime.fromisoformat(run["result_retrieved_local"]))

    def test_single_credit_gain_was_a_different_answer_before_deadline(self):
        rows=list(map(strict_json,(ROOT/"agent/codex-steps-b.jsonl").read_bytes().splitlines()))
        expected=step.project.sha("113246208")
        for i,cap in [(17,256),(22,512)]:
            x=rows[i]
            self.assertEqual(x["task"],[1,cap,2])
            self.assertEqual(x["request"]["context"],2223)
            self.assertEqual(x["result"]["actions"][0]["observed_kv"],113246208)
            self.assertLess(x["reading"]["elapsed_s"],60)
            self.assertEqual(x["result"]["reply_sha256"]==expected,cap==512)

    def test_recompute_original_ledger_and_each_task(self):
        self.check_study(GROUP)

    def test_explicit_controls_registered_before_inference(self):
        from datetime import datetime as dt
        from research.measure import file_hash
        base=ROOT/"qualification"
        path=base/"codex-greedy-workflow.json"
        self.assertEqual(file_hash(path),"1ce03445415d0035874a92ef6ceec4372c0c49006d1d558c707b118bc937479a")
        info=strict_json(path.read_bytes())
        recorded=strict_json((base/"codex-greedy-records.json").read_bytes())
        self.assertEqual(info["revision"],recorded["revision"])
        for job,receipt in zip(info["panels"],recorded["receipts"],strict=True):
            label=job["panel"]
            rows=(ROOT/"agent"/f"codex-greedy-{label}.jsonl").read_bytes().splitlines()
            cfg=strict_json(rows[0])["configuration"]
            self.assertEqual((job["job"],job["run"],job["attempt"]),(receipt["job"],receipt["run"],1))
            registration=dt.fromisoformat(job["registered"])
            self.assertEqual(round(registration.timestamp()*1000),cfg["registration"]["registered_ms"])
            capture=dt.fromisoformat(job["before_model"])
            self.assertEqual(round(capture.timestamp()*1000),cfg["capture_ms"])
            register,restore,recover,verify,prepare,exercise,report,archive=job["steps"]
            self.assertEqual(restore["conclusion"],"skipped")
            for phase in (register,recover,verify,prepare,exercise,report,archive):
                self.assertEqual(phase["conclusion"],"success")
            self.assertLessEqual(dt.fromisoformat(register["started_at"]),registration)
            self.assertLess(registration,dt.fromisoformat(prepare["started_at"]))
            self.assertLessEqual(dt.fromisoformat(exercise["started_at"]),capture)
            self.assertLess(capture,dt.fromisoformat(report["started_at"]))

    def test_recompute_explicit_decoding_and_each_task(self):
        self.check_study("codex-greedy")

    def check_study(self,group):
        dispatch,records,decision=[strict_json((ROOT/"qualification"/(group+"-"+suffix+".json")).read_bytes())
                                    for suffix in ("dispatch","records","decision")]
        data=[]
        raw=[]
        index=strict_json((ROOT/"runs.json").read_bytes())
        self.assertEqual(records["revision"],receipts.ARCHIVES[group][0])
        for panel,receipt in zip("ab",records["receipts"],strict=True):
            path=ROOT/"agent"/(group+"-"+panel+".jsonl")
            body=path.read_bytes()
            rows=list(map(strict_json,body.splitlines()))
            raw.append(body)
            data.append(rows)
            self.assertEqual(index["agent/"+path.name],
                             {k:receipt[k] for k in ("run","job","revision","records","sha256","outcome")}
                             |{"artifact":receipt["file"]})
            self.assertEqual(receipt["run"],dispatch["assignments"][panel])
            self.assertEqual(receipt["attempt"],1)
            self.assertEqual(rows[0]["configuration"]["run"],receipt["run"])
            self.assertEqual(receipt["records"],len(rows))
            cfg=rows[0]["configuration"]
            controlled=group=="codex-greedy"
            if controlled:
                self.assertEqual(cfg["registration"]["assignments"],dispatch["assignments"])
                self.assertLess(cfg["registration"]["registered_ms"],cfg["capture_ms"])
            report=step.score(rows)
            self.assertEqual(report,strict_json((path.parent/(path.stem+"-summary.json")).read_bytes()))
            self.assertFalse(report["serving_gain"] or report["gpu_measured"])
            if "stopped" in report:
                self.assertFalse(report["qualified"])
                self.assertEqual(rows[-1]["recorded"]+rows[-1]["remaining"],36)
                continue
            self.assertEqual(len(rows),65)
            for cap in [256,512]:
                tasks=[r for r in rows if "task" in r and r["task"][1]==cap]
                self.assertEqual(len(tasks),18)
                self.assertTrue(all(t["verified"] is True for t in tasks))
                right=credit=0
                for task in tasks:
                    c=task["request"]["context"]
                    slots=task["request"]["slots"]
                    expected=((c+255)//256)*256*12288*slots
                    counts=task["counters"]
                    outcome=task["result"]
                    success=(outcome.get("finished") is True and outcome.get("exit")==0 and
                             outcome.get("final_after")==1 and outcome.get("actions")==[
                             dict(command_sha256=step.identity(step.project.command(c,slots)),
                                  observed_kv=expected,success=True)] and
                             outcome.get("reply_sha256")==step.project.sha(str(expected))
                             and counts["responses_started"]==counts["responses_completed"]>=2
                             and not counts["rejected"] and not counts["cancelled"])
                    right+=success
                    reading=task["reading"]
                    self.assertAlmostEqual(reading["finished_s"]-reading["submitted_s"],reading["elapsed_s"],places=5)
                    credit+=bool(success and reading["elapsed_s"]<=(90 if slots==1 else 60) and
                                 step.valid(reading) and step.plausible_timer(reading)
                                 and (not controlled or step.greedy.confirmed(task)))
                metrics=report["metrics"][str(cap)]
                self.assertEqual(metrics["credit"],credit)
                self.assertEqual(metrics["correct"],right)
                if controlled:
                    obs=report["stream"]["settings"][str(cap)]
                    calls=[call for t in tasks for call in t["calls"]]
                    self.assertEqual(obs["calls"],len(calls))
                    self.assertEqual(obs["verified_calls"],sum(map(step.greedy.valid_call,calls)))
                    self.assertEqual(obs["verified_tasks"],sum(map(step.greedy.confirmed,tasks)))
                    required=dict(temperature=0.0,top_p=1.0,seed=11,max_output_tokens=512)
                    self.assertEqual(cfg["controls"],required)
                    for call in calls:
                        if step.greedy.valid_call(call):
                            self.assertEqual(call["controls"],required)
                            self.assertEqual(call["created"],call["completed"])
                            self.assertEqual(call["created"],{k:v for k,v in required.items() if k!="seed"})
                            self.assertLessEqual(call["cached_tokens"],call["input_tokens"])
                self.assertEqual(metrics["first"]+metrics["warm"],credit)
                self.assertEqual(metrics["rejected"],sum(t["counters"]["rejected"] for t in tasks))
        self.assertEqual(step.compare(data,raw=raw,dispatch=dispatch,records=records),decision)
        self.assertFalse(decision["default_change"] or decision["serving_gain"] or decision["gpu_measured"])
        tamper=deepcopy(records)
        tamper["receipts"][1]["digest"]="sha256:"+"0"*64
        with self.assertRaisesRegex(ValueError,"original archive"):
            step.compare(data,raw=raw,dispatch=dispatch,records=tamper)

    def test_controlled_first_turn_and_deadline_sensitivity(self):
        from research import planner_parts
        from research.measure import file_hash
        source=ROOT/"qualification/codex-greedy-breakdown.json"
        self.assertEqual(file_hash(source),"9bd52b0f6ff5ad43e8ec1aac760c828ad9bec7894c94520cfd2fa7fa4b81d723")
        data=planner_parts.observed()
        self.assertEqual(data,strict_json(source.read_bytes()))
        for panel,report in zip("ab",data,strict=True):
            rows=list(map(strict_json,(ROOT/f"agent/codex-greedy-{panel}.jsonl").read_bytes().splitlines()))
            pairs={}
            for row in rows:
                if "task" in row:
                    rnd,cap,index=row["task"]
                    pairs.setdefault((rnd,index),{})[cap]=row
            self.assertEqual(len(pairs),18)
            self.assertTrue(report["exploratory"])
            self.assertFalse(report["serving_gain"] or report["change_default"])
            changes=[]
            for pair in pairs.values():
                left,right=[pair[k]["calls"] for k in [256,512]]
                self.assertEqual(left[0]["wire"],right[0]["wire"])
                self.assertNotEqual(left[1]["wire"],right[1]["wire"])
                changes.append(right[0]["first_ms"]-right[0]["queue_ms"]-left[0]["first_ms"]+left[0]["queue_ms"])
            self.assertLess(max(changes),0)
            self.assertAlmostEqual(sum(changes)/18,report["metrics"]["first_delta"]["change_ms"],places=5)
            metrics=report["metrics"]
            self.assertAlmostEqual(metrics["task"]["change_ms"],
                                   sum(v["change_ms"] for k,v in metrics.items() if k!="task"),places=5)
            for seconds in (59,60,61,63):
                credits=[sum(p[cap]["reading"]["elapsed_s"]<=seconds for (_,n),p in pairs.items() if n)
                         for cap in (256,512)]
                self.assertEqual(report["warm_sensitivity"][str(seconds)],credits)
        self.assertEqual(data[1]["warm_sensitivity"]["59"],[5,5])
        self.assertEqual(data[1]["warm_sensitivity"]["60"],[5,10])
        self.assertEqual(data[1]["warm_sensitivity"]["63"],[12,12])

    def test_controlled_displacements_and_clock_sensitivity(self):
        from research.repeat_calls import exact_interval
        ledgers=[list(map(strict_json,(ROOT/f"agent/codex-greedy-{p}.jsonl").read_bytes().splitlines()))
                 for p in "ab"]
        pairs=[]
        for rows in ledgers:
            pairs.append({tuple(r["task"]):r for r in rows if "task" in r})
        self.assertEqual(set(pairs[0]),set(pairs[1]))
        for key in pairs[0]:
            a,b=[panel[key]["calls"][0] for panel in pairs]
            self.assertNotEqual(a["wire"],b["wire"])
            self.assertEqual(b["input_tokens"]-a["input_tokens"],2)
        amd=pairs[1]
        gains=[]
        deltas=[]
        for i in range(6):
            sensitivity={256:0,512:0}
            for n,deadline in enumerate([90,60,60]):
                times=[]
                for cap in (256,512):
                    r=amd[i,cap,n]["reading"]
                    times.append(r["elapsed_s"])
                    end=amd[i,cap,n+1]["reading"]["submitted_s"] if n<2 else r["finished_s"]
                    sensitivity[cap]+=int(end-r["submitted_s"]<=deadline)
                if times[0]>deadline>=times[1]:
                    left,right=[amd[i,cap,n]["calls"] for cap in (256,512)]
                    self.assertEqual((left[0]["cached_tokens"],right[0]["cached_tokens"]),(0,0))
                    self.assertEqual(abs(left[1]["input_tokens"]-right[1]["input_tokens"]),1)
                    lead=(left[0]["first_ms"]-left[0]["queue_ms"])-(right[0]["first_ms"]-right[0]["queue_ms"])
                    gains.append(times[0]-lead/1000)
            deltas.append(sensitivity[512]-sensitivity[256])
        self.assertEqual([round(v,3) for v in gains],[60.461,60.012,59.606,59.931,60.459])
        self.assertEqual(deltas,[0,0,1,2,1,0])
        self.assertEqual(exact_interval(deltas)[0],0)
