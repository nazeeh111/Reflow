"""Known-clock fixtures and replay of the same recorded measurements."""
from collections import Counter
import copy
import unittest

from research import prefill as p
from tests.test_sampling import report


def fake(start=1):
    source=report(start)
    cfg=dict(p.SPEC,revision="1"*40,hardware="fixture",cpu_count=4)
    data=[dict(configuration=cfg,id=p.identity(cfg))]
    for step in p.STEPS:
        data.append(dict(source[1],preparation=step))
    for arm in p.ARMS:
        control=copy.deepcopy(source[2+p.s.MODES.index(arm.mode)])
        control["check"]["direct_integrity"]=arm.name
        data.append(control)
    for i in p.RANGE:
        pos=5+i*7
        data.append(dict(source[pos],wire=source[pos]["wire"][0]))
        for arm in p.layout(i):
            ref=next(v for v in source[pos+1:pos+7] if not v["reuse"] and v["mode"]==arm.mode)
            row=copy.deepcopy(ref)
            row["trial"].update(stage="prefill",settings=vars(arm).copy(),name=arm.name)
            data.append(row)
    data.append(dict(verified_end=True))
    return data


class Prefill(unittest.TestCase):
    def test_every_setting_runs_once_in_every_position_with_all_neighbors(self):
        rows=[p.layout(i) for i in p.RANGE]
        for seq in [*rows,*zip(*rows)]:
            self.assertCountEqual(seq,p.ARMS)
        adjacent=Counter((a,b) for row in rows for a,b in zip(row,row[1:]))
        self.assertEqual(len(adjacent),30)
        self.assertEqual(set(adjacent.values()),{1})
        self.assertEqual(len(p.excluded()),30)

    def test_counts_and_neutral_decision(self):
        x=fake()
        result=p.grade(x)
        self.assertEqual(result["reference_signatures"],1)
        self.assertEqual(sum(m[t]["arrivals"] for m in result["metrics"].values() for t in p.s.PHASES),576)
        self.assertTrue(all(not item["passed"] for pair in result["changes"].values() for item in pair.values()))
        self.assertFalse(result["serving_gain"])

    def test_reject_wrong_input_order_hash_or_cache(self):
        baseline=fake()
        for fault in ("selector","same-cache","held-out","binary","identity","missing-control","failed-control"):
            dataset=copy.deepcopy(baseline)
            if fault=="selector":
                dataset[11]["trial"]["settings"]["prefill"]=128
            if fault=="same-cache":
                dataset[11]["before"]=dict(dataset[11]["before"],sha256="0"*64)
            if fault=="held-out":
                dataset[10]["wire"].reverse()
            if fault=="binary":
                dataset[0]["configuration"]["binaries"]["unsampled"]="a"*64
                dataset[0]["id"]=p.identity(dataset[0]["configuration"])
            if fault=="identity":
                dataset[11],dataset[12]=dataset[12],dataset[11]
            if fault=="missing-control":
                dataset[4]["check"]["results"].pop()
            if fault=="failed-control":
                dataset[9]["check"]["results"][5]["passed"]=False
            with self.assertRaises(ValueError,msg=fault):
                p.grade(dataset)

    def test_inconsistent_clocks_or_native_usage_cannot_earn_or_match(self):
        work=p.s.workload(1,False)
        base=report()[6]["trial"]["phases"][0]
        for fault in ("end","wait","prompt-time","ttft","prompt_n","cache_n","predicted_n","missing","order"):
            phase=copy.deepcopy(base)
            row=phase["rows"][0]
            if fault=="end":
                row["progress"][-1][0]=12699
            elif fault=="wait":
                row["native_queue_ms"]=15
            elif fault=="prompt-time":
                row["timings"]["prompt_ms"]=12693
            elif fault=="ttft":
                row["timings"]["time_to_first_token_ms"]=200
            elif fault=="missing":
                row.pop("progress")
            elif fault=="order":
                row["progress"].reverse()
            else:
                row["timings"][fault]=96
            result=p.s.score_phase(phase,work,False,True)
            self.assertEqual(result["credited"],7,fault)
            self.assertEqual(result["rows"][0]["status"],"invalid_usage",fault)
            self.assertFalse(p.s.contrast([result]*6,[result]*6)["passed"])

    def test_missing_coverage_keeps_every_failed_offer(self):
        data=fake()
        item=data[11]
        item["coverage"].update(elapsed_s=.01,host_ms=p.distribution([]))
        trial=item["trial"]
        trial.update(startup_s=None,cost_s=.01,failure="RuntimeError",memory=[])
        for phase in trial["phases"]:
            phase.pop("elapsed_s")
            phase.update(failed=8,eligible=False,credited=0,
                         rows=[dict(id=r["id"],status="worker_error",correct=False,budget_ms=r["budget_ms"],
                                    abort_ms=10) for r in phase["rows"]])
        stats=p.grade(data)
        row=stats["metrics"][trial["name"]]
        self.assertEqual((row["missing_tree_wake"],row["failures"]),(1,1))
        for t in p.s.PHASES:
            self.assertEqual((row[t]["missing"],row[t]["credits"],row[t]["arrivals"]),(8,40,48))

    def test_first_interruption_failure_stops_new_launches(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        from research import direct_integrity as d
        for fail in (True,False):
            with patch.object(d,"server",side_effect=lambda *a,**kw:nullcontext((1,2))) as start, \
                 patch.object(d,"check_completion",side_effect=[{"answer":1},{"answer":2}]), \
                 patch.object(d,"interrupt",side_effect=ValueError("missing") if fail else None):
                record=d.check_direct(None,"fixture",p.ARMS[0],4096)
            self.assertFalse(record["passed"])
            self.assertEqual((len(record["results"]),start.call_count),(1,2))

    def test_qualification_requires_consistent_timing_and_reference_in_both_jobs(self):
        from functools import lru_cache
        from unittest.mock import patch
        base=[fake(),fake(14)]
        for study in base:
            for row in study:
                if "trial" not in row or row["trial"]["settings"]["prefill"]==128:
                    continue
                row["coverage"].update(elapsed_s=30,rss_samples=600)
                row["coverage"]["host_ms"]["n"]=600
                row["trial"]["cost_s"]=29
                for phase in row["trial"]["phases"]:
                    phase.update(elapsed_s=13,rss_samples=260,credited=7,on_time=7,late=1)
                    phase["host_ms"]["n"]=260
                    phase["rows"][0]["e2e_ms"]=12300
        # Reuse the fixed-seed bootstrap distribution for equal synthetic vectors.
        cached=lru_cache(None)(p.s.paired_interval)
        with patch.object(p.s,"paired_interval",lambda vector:cached(tuple(vector))):
            self.assertEqual(p.compare(base)["eligible_prefills"],[128])
            changed=copy.deepcopy(base)
            for block in changed[0]:
                if "trial" in block and block["trial"]["settings"]["prefill"]==128:
                    phase=block["trial"]["phases"][0]
                    phase["rows"][0]["progress"][-1][0]=12699
                    phase["rows"][0]["timings"]["prompt_ms"]=12693
            self.assertEqual(p.compare(changed)["eligible_prefills"],[])
            for check in base[1][4:10]:
                for r in check["check"]["results"]:
                    r["expected"]["sha256"]="d"*64
                    r["actual"]["sha256"]="d"*64
            result=p.compare(base)
            self.assertEqual((result["reference_signatures"],result["eligible_prefills"]),(2,[]))
