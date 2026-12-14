"""Synthetic failures and exact readback of the two public development jobs."""
from collections import Counter
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

from reflow.server import validate
from research import hint_check as h
from tools.report import render
from tests.test_release import records


def fixture(panel="a",seed=5):
    cfg=dict(h.SPEC,revision="c"*40,cpu="fixture",logical=4,available=4,panel=panel,attempt=1,run=10+ord(panel),
             exclusions=h.identity(sorted(h.excluded())))
    result=[dict(configuration=cfg,id=h.identity(cfg)),dict(seed=seed,ready_s=2,session_hash=h.identity(panel))]
    report=records()["qwen35-08b/magnitude"]["integrity"]
    for stage,block in h.blocks(seed,panel):
        if stage==6:
            result.append(dict(integrity=report,seconds=8))
        for j,(item,_) in enumerate(block):
            ns=item["expected"]
            if item["variant"]!="separate" and len(ns)==2:
                ns=ns[:1]
            calls=[dict(n=n,right_function=True,id_hash=h.identity([n,item])) for n in ns]
            result.append(dict(offer=dict(item,calls=calls,error=None,queue_ms=1,http_status=200,elapsed_s=1.,
                                     arrival_s=j,dispatch_s=j+.01,completion_s=j+1,service_s=.95)))
        n=len(block)
        result.append(dict(window=stage,elapsed_s=n,observed_s=n+.01,sum_ms=0.,stable=True,peak_rss=1<<30,
                      host=dict(n=20*n,min=0,p50=0,p95=0,p99=0,max=0),rss_complete=True,
                      rss_samples=18*n,sampler_error=None,max_rss_gap_s=.09))
    return result+[dict(verified_end=True,elapsed_s=540)]


def manifest(sets):
    jobs=[]
    for i,d in enumerate(sets):
        c=d[0]["configuration"]
        jobs.append(dict(revision=c["revision"],panel=c["panel"],attempt=1,job=10000+i,run=c["run"],
                         records=len(d),outcome="success",artifact="hint-check.jsonl",
                         sha256=h.pilot.host_calls.record_digest(d)))
    return dict(revision=sets[0][0]["configuration"]["revision"],jobs=jobs)


def compare(sets,meta):
    index={"serving/hint-check-"+r["panel"]+".jsonl":{k:v for k,v in r.items() if k not in ("attempt","panel")}
           for r in manifest(sets)["jobs"]}
    return h.compare(sets,meta,index=index)


class Hints(unittest.TestCase):
    def test_pilot_is_an_observation_on_known_questions(self):
        runs=[]
        for letter in "ab":
            path=h.repeat.ROOT/f"serving/hint-pilot-{letter}.jsonl"
            rows=list(map(h.strict_json,path.read_bytes().splitlines()))
            expected=h.strict_json(path.with_name(path.stem+"-summary.json").read_bytes())
            report=h.pilot.grade(rows)
            self.assertEqual(report,expected)
            self.assertEqual({k:v["correct"] for k,v in report["summary"].items()},
                             dict(base=24,repeat=33,separate=48,count=48))
            runs.append(rows)
        self.assertEqual(h.pilot.select(runs),dict(planned=384,candidate="separate",deploy=False,serving_gain=False))

    def test_new_draws_are_disjoint_even_with_equal_seeds(self):
        self.assertEqual(len(h.excluded()),713)
        for seed in (0,2**63-1):
            seen=set()
            for panel in "ab":
                stages=dict(h.blocks(seed,panel))
                self.assertEqual(tuple(stages),h.STAGES)
                for stage,entries in stages.items():
                    control=stage in ("start","end")
                    if not control:
                        orders=Counter(tuple(r["variant"] for r,_ in entries[i:i+3]) for i in range(0,36,3))
                        self.assertEqual(orders,dict.fromkeys(h.ORDER,2))
                    for i in range(0,len(entries),3):
                        pair=entries[i:i+3]
                        task=pair[0][0]
                        key=(task["function"],tuple(task["expected"]))
                        if control:
                            self.assertIn(key,h.excluded())
                        else:
                            self.assertNotIn(key,h.excluded())
                            self.assertNotIn((key,task["api"]),seen)
                            seen.add((key,task["api"]))
                        bodies={r["variant"]:b for r,b in pair}
                        for r,b in pair:
                            self.assertEqual(r["request_id"],h.identity(b))
                            validate(json.dumps(b).encode(),h.pilot.MODEL,responses=r["api"]=="responses")
                            original=dict(bodies["base"])
                            if isinstance(stage,int):
                                original["cache_salt"]=b["cache_salt"]
                            if stage=="transfer":
                                self.assertNotIn("cache_salt",b)
                            if control and "cache_salt" in b:
                                original["cache_salt"]=b["cache_salt"]
                            self.assertEqual(h.pilot.instruction(task["api"],original,h.SPEC["hints"][r["variant"]]),b)
            self.assertEqual(len(seen),312)

    def test_both_comparisons_must_hold_without_any_loss(self):
        a,b=fixture(),fixture("b",7)
        self.assertEqual(compare([a,b],manifest([a,b])),dict(eligible_for_installed_test=True,offers=1044,questions=104,
                                                    serving_gain=False,gpu_measured=False))
        with self.assertRaises(ValueError):
            compare([a,a],manifest([a,b]))
        for fault in ("missing","transfer","guard","late","wait","gap","rss","rejected","blank","clock","swap","control"):
            d=copy.deepcopy(b)
            def chosen(stage):
                return next(r["offer"] for r in d if "offer" in r and r["offer"]["stage"]==stage
                            and r["offer"]["variant"]=="separate")
            window=next(r for r in d if r.get("window")==0)
            if fault in ("transfer","guard"):
                chosen("start" if fault=="guard" else "transfer")["calls"].clear()
            elif fault=="late":
                delayed=chosen(0)
                point=delayed["arrival_s"]
                for elem in d:
                    row=elem.get("offer")
                    if row and row["stage"]==0 and row["arrival_s"]>=point:
                        if row is delayed:
                            row["elapsed_s"]+=61
                        else:
                            row["arrival_s"]+=61
                        row["completion_s"]+=61
                        row["dispatch_s"]+=61
                window.update(elapsed_s=97,observed_s=97.01,rss_samples=1746)
                window["host"]["n"]=1940
                d[-1]["elapsed_s"]+=61
            elif fault=="gap":
                window.update(rss_samples=144,max_rss_gap_s=.25)
            elif fault=="wait":
                window["host"].update(n=12000)
            elif fault=="rss":
                window["peak_rss"]=4<<30
            elif fault=="rejected":
                chosen(1).update(error="ResponseError",http_status=429,calls=[])
            elif fault=="blank":
                chosen(1)["calls"][0].update(id_hash=" ")
            elif fault=="clock":
                window["elapsed_s"]=1
            elif fault=="swap":
                d[3],d[4]=d[4],d[3]
            elif fault=="missing":
                d.pop(78)
            elif fault=="control":
                next(r for r in d if "integrity" in r)["integrity"]["rows"][0]["cancellations"]=False
            if fault in ("clock","swap","missing","control"):
                with self.assertRaises((ValueError,RuntimeError),msg=fault):
                    h.grade(d)
            else:
                self.assertFalse(h.grade(d)["passed"],fault)
        for row in a:
            if "offer" in row and row["offer"]["variant"]=="repeat":
                r=row["offer"]
                r["calls"]=[dict(n=n,right_function=True,id_hash=h.identity(n)) for n in r["expected"]]
        self.assertFalse(compare([a,b],manifest([a,b]))["eligible_for_installed_test"])

    def test_whole_ledger_can_be_exported(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"hint-check.jsonl"
            p.write_bytes(b"".join(json.dumps(r).encode()+b"\n" for r in fixture()))
            output=io.StringIO()
            render(p.parent,output)
            self.assertIn("END_LEDGER hint-check.jsonl 541",output.getvalue())

    def test_position_alone_cannot_promote_an_instruction(self):
        sets=[fixture("a",173),fixture("b",187)]
        for data in sets:
            order=Counter()
            triplet=[]
            for entry in data:
                r=entry.get("offer")
                if not r or type(r["stage"]) is not int:
                    continue
                r["calls"]=[dict(n=n,right_function=True,id_hash=h.identity(n)) for n in r["expected"]]
                triplet.append(r["variant"])
                if len(triplet)==3:
                    order[r["api"],r["function"],tuple(triplet)]+=1
                    if r["function"]=="load_item" and r["api"]=="chat":
                        r["calls"].pop()
                    triplet=[]
            for api in h.PATHS:
                for family in ("load_item","lookup","read_item","fetch_entry","read_number_by_id"):
                    n=1 if family in ("read_item","fetch_entry") else 2
                    self.assertEqual([order[api,family,s] for s in h.ORDER],[n]*6)
            score=h.grade(data)
            self.assertEqual([score["scores"]["double"][k]["correct"] for k in h.ARMS],[68]*3)
        self.assertFalse(compare(sets,manifest(sets))["eligible_for_installed_test"])

    def test_dispatch_includes_previous_write(self):
        from unittest.mock import patch
        output=[]
        with patch.object(h.time,"perf_counter",side_effect=[10,10.001,11,72,73]), \
             patch.object(h.first,"ask",return_value=dict(elapsed_s=.95)):
            self.assertEqual(h.serial(0,None,[({},{}),({},{})],output.append),63)
        last=output[1]["offer"]
        self.assertEqual((last["arrival_s"],last["dispatch_s"],last["elapsed_s"]),(1,62,62))

    def test_no_job_substitution_or_clock_overflow(self):
        data=[fixture("a",5),fixture("b",7)]
        for fault in ("outcome","attempt","sha256","run","revision","job"):
            m=manifest(data)
            task=m["jobs"][0]
            task[fault]=dict(outcome="failure",attempt=2,sha256="f"*64,run=22,revision="1"*40,
                             job=m["jobs"][1]["job"])[fault]
            with self.assertRaises(ValueError,msg=fault):
                compare(data,m)
        swapped=manifest(data)
        a,b=swapped["jobs"]
        a["job"],b["job"]=b["job"],a["job"]
        with self.assertRaises(ValueError):
            compare(data,swapped)
        row=next(x for x in data[0] if x.get("window")==0)
        row["host"].update(n=718,min=49,p50=49,p95=49,p99=49,max=49)
        for total in (718*49,100):
            row["sum_ms"]=total
            self.assertFalse(h.timer_fits(row))
        row["elapsed_s"]+=61
        row["observed_s"]+=61
        data[0][-1]["elapsed_s"]+=61
        with self.assertRaisesRegex(ValueError,"impossible observation window"):
            h.grade(data[0])
        data[1][0]["configuration"]["attempt"]=2
        data[1][0]["id"]=h.identity(data[1][0]["configuration"])
        with self.assertRaises(ValueError):
            h.grade(data[1])

    def test_wrong_action_is_unsafe_even_if_unaffected(self):
        data=fixture()
        for m in data:
            r=m.get("offer",{})
            if r.get("stage")=="transfer" and r["function"]=="read_row" and r["api"]=="chat":
                r["calls"][0]["n"]=9999
        score=h.grade(data)
        self.assertFalse(score["passed"])
        for comparison in score["comparisons"].values():
            self.assertEqual((comparison["changed_errors"],comparison["unsafe_errors"]),(0,1))
