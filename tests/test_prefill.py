"""Known-clock fixtures and replay of the same recorded measurements."""
from collections import Counter
import copy
import unittest

from research import prefill as p
from tests.test_sampling import report


def fake(start=1,wave=False,*,panel=None):
    spec,steps,arms=p.design(wave,intermediate=panel is not None)
    source=report(start)
    cfg=dict(spec,revision="1"*40,hardware="fixture",cpu_count=4)
    if panel:
        cfg.update(panel=panel,run=10000+start,attempt=1,cpus_available=4)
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
            if panel:
                row["kernel_changes"]=[]
                for phase in row["trial"]["phases"]:
                    for entry in phase["rows"]:
                        entry["prefill_counts"]=[[0,entry["input_tokens"],0]]
            if wave or panel:
                for phase in row["trial"]["phases"]:
                    # With 20 observations nearest-rank p99 is the maximum.
                    phase["host_ms"]["p99"]=phase["host_ms"]["max"]
            data.append(row)
    data.append(dict(verified_end=True))
    return data


def verification(sets):
    import json,hashlib
    raw=[b"".join((json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode()
                  for r in d) for d in sets]
    cfgs=[d[0]["configuration"] for d in sets]
    assignments={c["panel"]:c["run"] for c in cfgs}
    receipts=[dict(file="intermediate.jsonl",assignments=assignments,id=100+i,job=880+i,revision=c["revision"],
                   bytes=400,digest="sha256:"+"0"*64,sha256=hashlib.sha256(raw[i]).hexdigest(),outcome="success",
                   archive="disconnected-qwen35-4b-intermediate-"+c["panel"],records=len(sets[i]),
                   attempt=1,run=c["run"]) for i,c in enumerate(cfgs)]
    return dict(raw=raw,dispatch=dict(assignments=dict(assignments),revision=cfgs[0]["revision"]),
                records=dict(receipts=receipts,review=9876,revision=cfgs[0]["revision"],source="9"*40))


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

    def test_intermediate_step_requires_unchanged_data_and_matched_dispatch(self):
        from functools import lru_cache
        from unittest.mock import patch
        self.assertEqual(p.design(intermediate=True)[1],(256,512,384))
        self.assertEqual(len(p.excluded(intermediate=True)),54)
        sets=[fake(1,panel="a"),fake(21,panel="b")]
        for dataset in sets:
            for r in dataset:
                if "trial" not in r:
                    continue
                if r["mode"]=="reflow":
                    r["kernel_changes"]=[dict(path_hash="4"*64,kind="record-lock",before=None,
                                              after=[0,p.variance.EMPTY])]
                    r["after"]=dict(r["before"],count=2,sha256="9"*64)
                launch=r["trial"]
                for meter in (r["coverage"],*launch["phases"]):
                    meter["host_ms"].update(min=0,p50=0,p95=0,p99=0,max=0)
                if launch["settings"]["prefill"]!=384:
                    r["coverage"].update(elapsed_s=30,rss_samples=600)
                    r["coverage"]["host_ms"]["n"]=600
                    launch["cost_s"]=29
                    for phase in launch["phases"]:
                        phase.update(elapsed_s=13,rss_samples=260,credited=7,on_time=7,late=1)
                        phase["host_ms"]["n"]=260
                        phase["rows"][0]["e2e_ms"]=12300
        cached=lru_cache(None)(p.s.paired_interval)
        with patch.object(p.s,"paired_interval",lambda v:cached(tuple(v))):
            self.assertEqual(p.compare(sets,**verification(sets))["eligible_prefills"],[384])
            expected=p.grade(sets[0])
            arm=p.Setup("reflow",384,1,None).name
            self.assertEqual(expected["changes"][arm]["cold"]["families"]["long"]["gained"],6)
            self.assertEqual(expected["metrics"][arm]["warm"]["progress"],{"zero_only":48})
            for change in ("late","lock","content","coverage","extra","same","progress","hash","clock"):
                altered=copy.deepcopy(sets)
                f=next(x for x in altered[0] if x.get("mode")=="reflow" and
                       x["trial"]["settings"]["prefill"]==384)
                phase=f["trial"]["phases"][0]
                if change=="late":
                    phase["rows"][0]["dispatch_wait_ms"]=26
                if change=="lock":
                    f["kernel_changes"][0]["kind"]="other"
                if change=="content":
                    f["kernel_changes"][0]["after"]=[1,"1"*64]
                    f["after"]["bytes"]+=1
                if change=="coverage":
                    phase["host_ms"].update(min=49,p50=49,p95=49,p99=49,max=49)
                if change=="clock":
                    phase["rows"][0]["progress"]=[[100,"preparing"],[200,"queued"],[210,"prefill"],[460,"generating"]]
                if change=="hash":
                    f["after"]["sha256"]="3"*64
                if change=="progress":
                    phase["rows"][0]["prefill_counts"]=[[35,34,0]]
                if change=="extra":
                    f["kernel_changes"]=[]
                if change=="same":
                    altered[1]=altered[0]
                if change in ("extra","same","progress","hash"):
                    with self.assertRaises(ValueError,msg=change):
                        p.compare(altered,**verification(altered))
                else:
                    self.assertEqual(p.compare(altered,**verification(altered))["eligible_prefills"],[],change)

    def test_preparation_failure_preserves_every_unstarted_offer(self):
        _,steps,arms=p.design(intermediate=True)
        for i,step in enumerate(steps):
            data=fake(1,panel="a")[:i+1]
            data.append(dict(failed_preparation=step,stage="startup",seconds=2.5,error="RuntimeError",verified_end=True,
                             unstarted=p.unstarted(arms,arms)))
            result=p.grade(data)
            self.assertEqual(result["failure"],"readiness")
            self.assertEqual((result["completed"],result["credits"],result["unstarted"]["offers"]),(0,0,576))
            self.assertEqual(len(result["unstarted"]["launches"]),36)
            data[-1]["unstarted"]["offers"]=0
            with self.assertRaises(ValueError):
                p.grade(data)

    def test_verify_live_run_ids_files_and_attempt_in_every_ledger(self):
        sets=[fake(1,panel="a"),fake(21,panel="b")]
        p.verify_jobs(sets,**verification(sets))
        for fault in ("run","panel","revision","attempt","bytes","result"):
            pair=copy.deepcopy(sets)
            if fault in ("run","panel","revision","attempt"):
                cfg=pair[0][0]["configuration"]
                cfg[fault]=dict(run=10021,panel="b",revision="a"*40,attempt=2)[fault]
                pair[0][0]["id"]=p.identity(cfg)
            v=verification(sets)
            if fault=="bytes":
                v["raw"][0]=v["raw"][0].replace(b"\n",b"\r\n")
            elif fault=="result":
                v["records"]["receipts"][0]["outcome"]="failure"
            else:
                v["raw"]=verification(pair)["raw"]
                v["records"]["receipts"][0]["sha256"]=p.hashlib.sha256(v["raw"][0]).hexdigest()
            with self.assertRaises(ValueError,msg=fault):
                p.verify_jobs(pair,**v)

    def test_progress_counts_are_observations_not_step_boundaries(self):
        row=fake(panel="a")[11]["trial"]["phases"][0]["rows"][0]
        self.assertEqual(p.prompt_progress(row),"zero_only")
        row["prefill_counts"][0][0]=25
        self.assertEqual(p.prompt_progress(row),"partial_seen")
        row["prefill_counts"][0][0]=34
        self.assertEqual(p.prompt_progress(row),"full_seen")
        row["prefill_counts"]=[]
        with self.assertRaises(ValueError):
            p.prompt_progress(row)
        row["progress"].pop(2)
        self.assertEqual(p.prompt_progress(row),"no_sample")

    def test_empty_kernel_inventory_stops_with_unstarted_plan(self):
        from contextlib import nullcontext
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        with TemporaryDirectory() as directory, \
             patch.dict(p.os.environ,REFLOW_REVISION="b"*40,REFLOW_RUN="111",REFLOW_ATTEMPT="1"), \
             patch.object(p.os,"cpu_count",return_value=4), \
             patch.object(p.os,"sched_getaffinity",return_value=range(4),create=True), \
             patch.object(p,"isolation",return_value=True),patch.object(p.os,"geteuid",return_value=1,create=True), \
             patch.object(p,"digest",side_effect=[p.s.STOCK,p.s.REFLOW]*2), \
             patch.object(p.Library,"load",return_value={"sha256":p.s.WEIGHTS}), \
             patch.object(p,"server",side_effect=lambda *a,**k:nullcontext()), \
             patch.object(p,"cpu_name",return_value="fixture"),patch.object(p.s,"distinct_draw") as draw:
            root=Path(directory)
            p.run(root,root/"intermediate.jsonl",panel="a")
            rows=p.s.read(root/"intermediate.jsonl")
        draw.assert_not_called()
        result=p.grade(rows)
        self.assertEqual((result["stage"],result["unstarted"]["offers"],result["credits"]),("inventory",576,0))
