"""Synthetic ledgers exercise the paired grader. No model scores are inferred here."""
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

from research import diagnosis_pairs as d
from tests.test_code_tasks import sample as original


def fixture(start=12300):
    records=original()
    cfg=dict(records[0]["configuration"],**d.PLAN)
    cfg["binaries"]=dict.fromkeys(d.MODES,"f"*64)
    records[0]=dict(configuration=cfg,id=d.identity(cfg))
    for i in range(d.code.ROUNDS):
        seed=start+i
        files,*_,answer=d.code.generate(i,seed)
        records[2+3*i].update(input_sha256=d.identity(files),seed=seed)
        for j,mode in enumerate(d.code.order(i,d.MODES)):
            trial=records[3+3*i+j]
            trial.update(run=mode,total_s=11,startup_s=1)
            for r in trial["rows"]:
                src=dict(r["result"],correct=False,worker_sha256="f"*64,input_sha256=d.identity(files),
                         expected_sha256=d.sha(answer),actual_sha256=d.sha("diagnosis"))
                r["reading"]["host"]=dict(n=101,min=0,p50=.2,p95=.4,p99=1,max=2)
                for q in r["calls"]:
                    q.update(request="a"*64,before_instruction="a"*64,inputs_hash="f"*64,tools_hash="b"*64)
                if mode=="direct":
                    r.update(result=src,credit=0,correct=False)
                else:
                    body=d.identity(d.split.final_request("diagnosis"))
                    r["calls"].append(dict(r["calls"][-1],tools_hash=d.identity(None),client_hash=body,
                                      before_instruction=body,request=body))
                    target=d.split.single.expected(answer)
                    r["result"]=dict(source=src,source_s=2.5,correct=True,diagnosis_sha256=src["actual_sha256"],
                            responses_completed=3,responses_started=3,formatted=True,final_request=body,
                            field_sha256={k:d.sha(v) for k,v in target.items()},literal_sha256=d.sha(answer))
    return records


class PairedDiagnosis(unittest.TestCase):
    def test_two_jobs_and_both_clocks_required(self):
        records=fixture()
        report=d.review(records)
        self.assertTrue(report["passed"])
        for p in report["phases"].values():
            self.assertEqual(p["first"],dict(pairs=8,same=8))
            self.assertEqual(p["paired_95"],[1,1])
            self.assertEqual(p["arms"]["split"]["formatting_calls"],8)
            self.assertEqual(p["arms"]["split"]["cli_exact_replies"],0)
        with self.assertRaises(ValueError):
            d.compare([records,records])
        other=fixture(65432)
        self.assertTrue(d.compare([records,other])["task_recommendation"])
        failed=other[4]["rows"][1]
        failed["reading"]["host"]["n"]=2
        self.assertFalse(d.compare([records,other])["task_recommendation"])

    def test_malformed_evidence_cannot_earn_credit(self):
        records=fixture()
        for case in ("cache","first","arm","calls","command","operator","literal","session","request",
                     "clock","offered tool","queue","unchanged","isolation","worker","task","input","rejected"):
            sample=copy.deepcopy(records)
            trial=sample[4]
            row=trial["rows"][0]
            out=row["result"]
            if case=="cache":
                trial["initial_cache"]={}
            if case=="first":
                row["calls"][0]["wire_sha256"]="a"*64
            if case=="arm":
                trial["run"]="direct"
            if case=="calls":
                row["calls"].pop()
            if case=="command":
                out["source"]["commands"][0]["read"]=False
            if case=="operator":
                out["field_sha256"]["operator"]=d.sha("<=")
            if case=="literal":
                out["literal_sha256"]=d.sha("corrupt")
            if case=="session":
                out["source"]["session_stable"]=False
            if case=="request":
                out["diagnosis_sha256"]=d.sha("wrong")
            if case=="clock":
                row["elapsed"]=91
            if case=="offered tool":
                row["calls"][-1]["tools_hash"]=d.sha("[]")
            if case=="queue":
                row["calls"][0]["queue_ms"]=1100
            if case=="unchanged":
                out["source"]["unchanged"]=False
            if case=="isolation":
                out["source"]["isolated"]=False
            if case=="worker":
                out["source"]["worker_sha256"]="a"*64
            if case=="task":
                sample[2]["seed"]+=1
            if case=="input":
                out["source"]["input_sha256"]="9"*64
            if case=="rejected":
                row["calls"][-1]["status"]=429
            with self.assertRaises((ValueError,KeyError),msg=case):
                d.review(sample)

    def test_incomplete_attempts_and_timeouts_count_against_the_offer(self):
        data=fixture()
        cold,warm=data[4]["rows"]
        cold.update(credit=0,correct=False,result=dict(error="TimeoutError",correct=False),calls=[])
        warm.update(credit=0,correct=False,
            result=dict(source=warm["result"]["source"],source_s=2.5,formatted=False,correct=False,error="HTTPError"))
        warm["calls"][-1].update(status=400,outputs=0)
        result=d.review(data)
        self.assertFalse(result["passed"])
        for phase in d.BUDGET:
            record=result["phases"][phase]
            self.assertFalse(record["complete"])
            self.assertEqual(record["arms"]["split"]["arrivals"],8)
            self.assertEqual(record["arms"]["split"]["credits"],7)
        self.assertEqual(result["phases"]["warm"]["arms"]["split"]["rejected_calls"],1)

    def test_experiments_select_one_worker_without_prompt_examples(self):
        home,binary,path=map(Path,("home","cli","ledger"))
        with patch.object(d.code,"run_pairs") as run:
            for examples in (False,True):
                d.code.experiment(home,binary,path,examples=examples)
                self.assertEqual(run.call_args.args[3],d.code.QUALITY if examples else d.code.MODES)
                self.assertIs(run.call_args.args[6]("plain",None),d.code.exercise)
            d.experiment(home,binary,path)
            _,_,_,arms,plan,start,choose=run.call_args.args
            self.assertEqual(arms,d.MODES)
            self.assertNotIn("examples_sha256",plan)
            first=start()
            self.assertIsInstance(first,d.split.Split)
            self.assertIs(choose("direct",first),d.code.exercise)
            self.assertIs(choose("split",first).keywords["frozen"],first)
            self.assertEqual(len(d.previous()),49)

    def test_published_draws_preserve_all_failures_and_field_grades(self):
        folder=Path(__file__).resolve().parents[1]/"evidence"/"agent"
        ledgers=[d.read(folder/f"codex-extract-{label}.jsonl") for label in ("a","b")]
        self.assertEqual(d.compare(ledgers),dict(unique=16,task_recommendation=False,serving_gain=False))
        mistakes=[]
        for n,(name,data) in enumerate(zip(("a","b"),ledgers)):
            report=d.review(data)
            self.assertEqual(report,d.strict_json((folder/f"codex-extract-{name}-summary.json").read_bytes()))
            self.assertEqual(report["stable_kernel_copies"],16)
            self.assertEqual(report["passed"],bool(n))
            phases=report["phases"]
            self.assertEqual([phases[p]["arms"]["split"]["credits"] for p in d.BUDGET],[[3,4],[8,8]][n])
            for phase in phases.values():
                self.assertEqual(phase["arms"]["direct"]["correct"],0)
                self.assertEqual((phase["first"]["same"],phase["cli_wire"]["same"]),(8,0))
                self.assertEqual(phase["lost_correct"],0)
            calls=[q for trial in data for row in trial.get("rows",[]) for q in row["calls"]]
            self.assertEqual(len(calls),[249,136][n])
            self.assertEqual(sum(not q.get("outputs") for q in calls),[4,0][n])
            self.assertEqual(sum(q.get("first_ms") is None for q in calls),[3,0][n])
            self.assertTrue(all(q["status"]==200 for q in calls))
            for i in range(d.code.ROUNDS):
                seed=data[2+3*i]["seed"]
                expected=d.split.single.expected(d.code.generate(i,seed)[-1])
                [trial]=[t for t in data[3+3*i:5+3*i] if t["run"]=="split"]
                for row in trial["rows"]:
                    if row["correct"]:
                        continue
                    result=row["result"]
                    if "field_sha256" in result:
                        self.assertEqual([k for k,v in expected.items() if result["field_sha256"][k]!=d.sha(v)],
                                         ["operator"])
                        mistakes.append((n,i,expected["operator"]))
                    else:
                        self.assertEqual((n,i,row["phase"],result["source"]["exit"]),(0,6,"warm","timeout"))
        self.assertEqual(len(mistakes),8)
        self.assertEqual({(n,i) for n,i,_ in mistakes},{(0,i) for i in range(2,7)})
        self.assertEqual(sum(op==">" for _,_,op in mistakes),3)

    def test_published_pairs_cannot_pass_with_impossible_evidence(self):
        path=Path(__file__).resolve().parents[1]/"evidence/agent/codex-extract-b.jsonl"
        for case in ("worker","short","empty","final"):
            data=d.read(path)
            trial=data[4]
            row=trial["rows"][0]
            r=row["result"]
            if case=="worker":
                trial["failure"]="ValueError"
            if case=="short":
                row["elapsed"]=14.41
            if case=="empty":
                r["source"]["actual_sha256"]=r["diagnosis_sha256"]=d.sha("")
            if case=="final":
                row["calls"][-1]["tools_hash"]=d.identity(["x"])
            with self.assertRaises(ValueError,msg=case):
                d.review(data)
