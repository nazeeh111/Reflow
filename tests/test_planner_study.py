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
        dispatch,records,decision=[strict_json((ROOT/"qualification"/(GROUP+"-"+suffix+".json")).read_bytes())
                                    for suffix in ("dispatch","records","decision")]
        data=[]
        raw=[]
        index=strict_json((ROOT/"runs.json").read_bytes())
        self.assertEqual(records["revision"],receipts.ARCHIVES[GROUP][0])
        for panel,receipt in zip("ab",records["receipts"],strict=True):
            path=ROOT/"agent"/(GROUP+"-"+panel+".jsonl")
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
                                 step.valid(reading) and step.plausible_timer(reading))
                metrics=report["metrics"][str(cap)]
                self.assertEqual(metrics["credit"],credit)
                self.assertEqual(metrics["correct"],right)
                self.assertEqual(metrics["first"]+metrics["warm"],credit)
                self.assertEqual(metrics["rejected"],sum(t["counters"]["rejected"] for t in tasks))
        self.assertEqual(step.compare(data,raw=raw,dispatch=dispatch,records=records),decision)
        self.assertFalse(decision["default_change"] or decision["serving_gain"] or decision["gpu_measured"])
        tamper=deepcopy(records)
        tamper["receipts"][1]["digest"]="sha256:"+"0"*64
        with self.assertRaisesRegex(ValueError,"original archive"):
            step.compare(data,raw=raw,dispatch=dispatch,records=tamper)
