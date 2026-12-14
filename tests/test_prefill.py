"""Known-clock fixtures and replay of the same recorded measurements."""
from collections import Counter
import copy
import unittest

from research import prefill as p
from tests.test_sampling import report


def fake(start=1,wave=False):
    spec,steps,arms=p.design(wave)
    source=report(start)
    cfg=dict(spec,revision="1"*40,hardware="fixture",cpu_count=4)
    data=[dict(configuration=cfg,id=p.identity(cfg))]
    for step in steps:
        data.append(dict(source[1],preparation=step))
    for arm in arms:
        control=copy.deepcopy(source[2+p.s.MODES.index(arm.mode)])
        control["check"]["direct_integrity"]=arm.name
        data.append(control)
    for i in p.RANGE:
        pos=5+i*7
        data.append(dict(source[pos],wire=source[pos]["wire"][0]))
        for arm in p.layout(i,arms):
            ref=next(v for v in source[pos+1:pos+7] if not v["reuse"] and v["mode"]==arm.mode)
            row=copy.deepcopy(ref)
            row["trial"].update(stage=spec["study"],settings=vars(arm).copy(),name=arm.name)
            if wave:
                for phase in row["trial"]["phases"]:
                    # With 20 observations nearest-rank p99 is the maximum.
                    phase["host_ms"]["p99"]=phase["host_ms"]["max"]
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

    def test_run_stops_before_draw_and_replays_unstarted_schedule(self):
        from contextlib import nullcontext
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        receipt=fake(1,True)
        failed=dict(receipt[4]["check"],passed=False,results=[dict(repeat=0,passed=False,error="ValueError")])
        with TemporaryDirectory() as directory, patch.dict(p.os.environ,REFLOW_REVISION="b"*40), \
             patch.object(p,"isolation",return_value=True), patch.object(p.os,"geteuid",return_value=1,create=True), \
             patch.object(p,"digest",side_effect=[p.s.STOCK,p.s.REFLOW]), \
             patch.object(p.Library,"load",return_value={"sha256":p.s.WEIGHTS}), \
             patch.object(p,"server",side_effect=lambda *a,**k:nullcontext()), \
             patch.object(p,"cpu_name",return_value="fixture"),patch.object(p,"snapshot",return_value=receipt[1]["calibrated"]), \
             patch.object(p,"check_direct",return_value=failed) as check,patch.object(p.s,"distinct_draw") as draw:
            home=Path(directory)
            p.run(home,home/"wave.jsonl",wave=True)
            rows=p.s.read(home/"wave.jsonl")
        check.assert_called_once()
        draw.assert_not_called()
        report=p.grade(rows)
        pending=report["unstarted"]
        self.assertEqual(report["credits"],0)
        self.assertEqual((len(pending["controls"]),len(pending["draws"]),len(pending["launches"]),pending["offers"]),
                         (5,6,36,576))
        self.assertEqual(p.compare([rows,rows])["unstarted_offers"],1152)
        pending["launches"].pop()
        with self.assertRaisesRegex(ValueError,"unexplained stop"):
            p.grade(rows)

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

    def test_frozen_observations_and_all_phases_are_reproducible(self):
        import json
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]/"evidence/serving"
        sets=[]
        for letter in "ab":
            rows=p.s.read(root/f"prefill-{letter}.jsonl")
            report=p.grade(rows)
            sets.append(rows)
            self.assertEqual(report,json.loads((root/f"prefill-{letter}-summary.json").read_bytes()))
            self.assertEqual(report["reference_signatures"],1)
            samples=[t for t in rows if "trial" in t]
            self.assertTrue(all(p.covered(m["host_ms"],m["elapsed_s"])
                         for t in samples for m in (t["coverage"],*t["trial"]["phases"])))
            cases=[r for t in samples for phase in t["trial"]["phases"] for r in phase["rows"]]
            self.assertEqual(len(cases),576)
            self.assertTrue(all(r["status"]=="complete" and r["cached_tokens"]==0 for r in cases))
            self.assertEqual(sum(r["correct"] for r in cases),576 if letter=="a" else 570)
            self.assertEqual(sum(r["correct"] and r["e2e_ms"]<=r["budget_ms"] for r in cases),
                             259 if letter=="a" else 262)
            self.assertTrue(all(r["answer"]==["59",[]] for r in cases if not r["correct"]))
            matches=[sum(r["input_tokens"] for r in phase["rows"] if r["id"]//4==wave)
                     for t in samples if t["trial"]["settings"]["prefill"]==512
                     for phase in t["trial"]["phases"] for wave in (0,1)]
            self.assertEqual((min(matches),max(matches)),(995,999))
        self.assertEqual(p.compare(sets),dict(planned=1152,eligible_prefills=[],reference_signatures=1,
                                             serving_gain=False,gpu_measured=False))

    def test_wave_requires_both_baselines_and_all_earlier_draws_excluded(self):
        from functools import lru_cache
        from unittest.mock import patch
        self.assertEqual(len(p.excluded(True)),42)
        sets=[fake(1,True),fake(21,True)]
        self.assertEqual(p.design(True)[1],(256,512,1024))
        def slow(row):
            row["coverage"].update(elapsed_s=30,rss_samples=600)
            row["coverage"]["host_ms"]["n"]=600
            row["trial"]["cost_s"]=29
            for phase in row["trial"]["phases"]:
                phase.update(elapsed_s=13,rss_samples=260,credited=7,on_time=7,late=1)
                phase["host_ms"]["n"]=260
                phase["rows"][0]["e2e_ms"]=12300
        cached=lru_cache(None)(p.s.paired_interval)
        with patch.object(p.s,"paired_interval",lambda v:cached(tuple(v))):
            for baseline in (256,512):
                for d in sets:
                    for q in d:
                        if "trial" in q and q["trial"]["settings"]["prefill"]==baseline:
                            slow(q)
                self.assertEqual(p.compare(sets)["eligible_prefills"],[] if baseline==256 else [1024])
            altered=copy.deepcopy(sets)
            first=next(t for t in altered[0] if "trial" in t and t["trial"]["settings"]["prefill"]==1024)
            first["coverage"]["host_ms"].update(n=50,max=80)
            self.assertFalse(p.compare(altered)["eligible_prefills"])
            for fault in ("gaps","wakes","blank","observed","usage"):
                altered=copy.deepcopy(sets)
                first=next(t for t in altered[0] if "trial" in t and t["trial"]["settings"]["prefill"]==1024)
                phase=first["trial"]["phases"][0]
                if fault=="gaps":
                    phase.update(rss_samples=4,max_rss_gap_s=.25)
                if fault=="wakes":
                    first["coverage"]["host_ms"].update(n=10000)
                if fault in ("gaps","wakes"):
                    self.assertFalse(p.compare(altered)["eligible_prefills"],fault)
                    continue
                if fault=="blank":
                    next(r for r in phase["rows"] if r["tool_ids"])["tool_ids"]=["  "]
                if fault=="observed":
                    altered[0][4]["check"]["results"][0]["observed"]["prefill"]=True
                if fault=="usage":
                    for dataset in altered:
                        for panel in dataset[4:10]:
                            for result in panel["check"]["results"]:
                                for kind in ("expected","actual"):
                                    result[kind]["prompt_tokens"]=True
                with self.assertRaises(ValueError,msg=fault):
                    p.compare(altered)
            with self.assertRaises(ValueError):
                p.compare([sets[0],fake(21,False)])
