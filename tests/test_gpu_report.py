"""In-memory accounting fixtures, never performance results."""
from copy import deepcopy
from dataclasses import asdict
import unittest

from reflow.models import CATALOG
from research.measure import identity, distribution
from research.gpu_report import summarize, validate
from research.gpu_inputs import MATCHED_TEMPLATE, TOKENIZER_SHA, expected_pins
from research.nvidia import ENGINE_SHA, VLLM, check_body, comparators, finalists, holdout_order, draw, gpu_trace, grid, wake_covered, wake_delays


def simulated_pair(arm, index, stage, tasks):
    rows = []
    for j in tasks:
        rows.append(dict(id=j["id"], budget_ms=j["budget_ms"], e2e_ms=20.0,
                         correct=False, status="rejected", http=429, dispatch_wait_ms=6))
    answer = [str(tasks[0]["expected"]), []]
    rows[0].update(status="complete",http=200, correct=True, answer=answer, output_hash=identity(answer),
                   tool_ids=[], input_tokens=50, cached_tokens=0,output_tokens=1)
    ticks=[i*.051 for i in range(1,25)]+[1.25]
    phases = [dict(phase=s, rows=rows, eligible=True, credited=1, on_time=1, correct=1,
                   failures=len(rows)-1, sample_coverage=True, sample_count=10, max_sample_gap_s=.125,
                   samples=[[i/8,10,20] for i in range(1,11)],wake_samples_ms=wake_delays(ticks),wake_ticks_s=ticks,
                   process_group_rss_peak=10, device_used_peak=20, wake_ms=distribution(wake_delays(ticks)),
                   elapsed_seconds=1.25,load_seconds=.005,completed_s=.8,output_tokens_s=None,
                   rejected=len(rows)-1) for s in ("cold","warm")]
    return dict(arm=arm.name, index=index, stage=stage, workload=identity(tasks), phases=phases,
                error=None, abort=False, observation_errors={},initial_observation_s=.01,elapsed_seconds=2.6, device_used_before=4,device_used_after=4)


class GPUAccounting(unittest.TestCase):
    def test_in_memory_ledger_never_authorizes_a_claim(self):
        candidates = grid(2,1<<30)
        config = dict(magnitude_pin=ENGINE_SHA, vllm=VLLM, weights=CATALOG["qwen35-08b"]["sha256"],
                      rounds=5, tuning_repeats=2, integrity_repeats=3, sampling_gap_s=1., gpu={"name":"GeForce test fixture","capacity":8<<30},
                      stock="a"*64,reflow="b"*64,harness="c"*64,context=4096,
                      loader=expected_pins(),tokenizer=TOKENIZER_SHA,vllm_template=MATCHED_TEMPLATE,
                      concurrency=2,cache_ceiling=1<<30,ram_limit_mib=8000,vram_limit_mib=8000,
                      host_limit_ms=50,grid=[asdict(a) | {"name":a.name} for a in candidates])
        data = [dict(configuration=config,id=identity(config))]
        seen = set()
        for i in range(2):
            tasks = gpu_trace(100+i,2)
            seen.update(identity(j["body"]) for j in tasks)
            data.append(dict(tune_seed=100+i,jobs=tasks))
            data.extend(simulated_pair(a,i,"tune",tasks) for a in candidates[::(-1 if i%2 else 1)])
        winners = finalists(candidates,[entry for entry in data if 'arm' in entry])
        data.append(dict(frozen={k:a.name for k,a in winners.items()},tuning_seconds=sum(row["elapsed_seconds"] for row in data if "arm" in row)))
        order = holdout_order(winners)
        for a in order:
            for j in range(3):
                ref = dict(sha256="1"*64,completion_tokens=5,prompt_tokens=55)
                probe = check_body(f"Interruption check {j}. " + "Local test. " * 32
                                   + "Write only the numbers 1 to 5, separated by commas.")
                checks = [dict(boundary="prefill",observed={"prefill":5,"prompt":12},after=ref),
                          dict(boundary="decode",observed={"visible_chunks":2},after=ref)]
                data.append(dict(integrity=a.name,repeat=j,checks=checks,seconds=10,
                                 fresh=ref,probe=identity(probe),launches=["reference","prefill","decode"]))
        for i in range(5):
            seed,tasks = draw(seen,2)
            data.append(dict(held_out_seed=seed,jobs=tasks))
            data.extend(simulated_pair(arm,i,"test",tasks) for arm in order[::(-1 if i%2 else 1)])
        data.append(dict(finished=True,artifacts_unchanged=True,promotion=False,review_needed=["synthetic"]))
        result = summarize(data)
        self.assertFalse(result["gain_claim"])
        self.assertIsNone(result["comparisons"]["stock to reflow"]["whole_replay"]["conditional_replays"])
        self.assertIn("joint-no-prefix to vllm-joint",result["comparisons"])
        self.assertIn("vllm-best to reflow",result["comparisons"])
        self.assertIn("stock-default to reflow-default",result["comparisons"])
        self.assertEqual(result["performance"][candidates[0].name]["cold"]["rejected"],35)
        self.assertEqual(result["comparisons"]["stock to reflow"]["warm"]["paired_95"],[0,0])
        wrong=dict(config,vllm_template="0"*64)
        with self.assertRaisesRegex(ValueError,"unmatched comparator"):
            summarize([dict(configuration=wrong,id=identity(wrong)),*data[1:]])
        data[-2]["phases"][0]["max_sample_gap_s"] = 30.
        with self.assertRaises(ValueError):
            summarize(data)

    def test_each_held_out_control_changes_exactly_the_described_setting(self):
        for concurrency in (2,4,8):
            arms=grid(concurrency,1<<30)
            index={a.name:a for a in arms}
            # Pick a nondefault joint winner at the larger budget.
            joint=next(a for a in arms if a.engine=="vllm" and a.capture and a.prefix
                       and a.prefill==512 and a.slots==concurrency and a.kv_bytes==1<<30)
            front=next(a for a in arms if a.engine=="stock" and a.prefill==128)
            tasks=gpu_trace(111,concurrency)
            tuning=[simulated_pair(a,i,"tune",tasks) for i in (0,1) for a in arms]
            for t in tuning:
                if t["arm"] in (joint.name,front.name):
                    t["elapsed_seconds"]-=.01
            winners=finalists(arms,tuning)
            self.assertEqual(winners["vllm-best"],joint)
            self.assertEqual(winners["vllm-joint"],joint)
            self.assertEqual(winners["stock"],front)
            self.assertEqual(winners["reflow-at-stock"].prefill,128)
            self.assertEqual(winners["reflow-at-stock"].slots,1)
            answer={"joint-compiled":{"capture":None},"joint-eager":{"capture":False},
                    "joint-no-prefix":{"prefix":False},"joint-neither":{"capture":None,"prefix":False},
                    "joint-other-prefill":{"prefill":128},"joint-other-slots":{"slots":1},
                    "joint-other-kv_bytes":{"kv_bytes":512<<20}}
            for name,edits in answer.items():
                self.assertEqual(asdict(winners[name]),asdict(joint)|edits)
                self.assertIn(winners[name],holdout_order(winners))
            self.assertEqual(len(set(holdout_order(winners))),len(holdout_order(winners)))
            for t in tuning:
                if t["arm"]==winners["joint-compiled"].name:
                    t["error"]="unavailable"
            selection=finalists(arms,tuning)
            self.assertIsNone(selection["joint-compiled"])
            self.assertIsNotNone(selection["vllm-compiled"])
            for t in tuning:
                arm=index[t["arm"]]
                if arm.capture:
                    t["error"]="unsupported"
            selection=finalists(arms,tuning)
            self.assertTrue(all(not selection[name] for name in answer))
            self.assertIsNone(selection["vllm-joint"])

    def test_payback_is_conditional_on_matched_failure_free_replays(self):
        from research.gpu_report import contrast
        def trial(good):
            row=dict(correct=True,status="complete",input_tokens=12,output_tokens=2,output_hash="8"*64,
                     cached_tokens=4,budget_ms=1000,e2e_ms=900 if good else 1100)
            return dict(error=None,elapsed_seconds=3 if good else 4,
                        phases=[dict(eligible=True,credited=int(good),rows=[dict(row)]) for _ in range(2)])
        old=[trial(False) for _ in range(5)]
        new=[trial(True) for _ in range(5)]
        def rec(items,verified=True):
            return contrast(old,items,10.2,verified)["whole_replay"]
        self.assertEqual(rec(new)["conditional_replays"],11)
        self.assertFalse(rec(new)["gain_claim"])
        self.assertIsNone(rec(new,False)["conditional_replays"])
        for patch in (lambda r:r.update(elapsed_seconds=4),
                      lambda r:r.update(error="late sensor failure"),
                      lambda r:r["phases"][0].update(eligible=False),
                      lambda r:r["phases"][1].update(credited=0),
                      lambda r:r["phases"][0]["rows"][0].update(cached_tokens=None),
                      lambda r:r["phases"][1]["rows"][0].update(output_hash="9"*64),
                      lambda r:r["phases"][1]["rows"][0].update(correct=False)):
            alt=deepcopy(new)
            patch(alt[2])
            self.assertIsNone(rec(alt)["conditional_replays"])


    def test_eligibility_cannot_erase_startup_or_dispatch_wait(self):
        arm=grid(4,1<<30)[0]
        tasks=gpu_trace(123,4)
        source=simulated_pair(arm,0,"test",tasks)
        cfg=dict(concurrency=4,ram_limit_mib=8192,vram_limit_mib=8192,sampling_gap_s=1.0,host_limit_ms=50)
        validate(source,arm.name,0,"test",tasks,cfg)
        for change in (lambda p:p["rows"][0].update(dispatch_wait_ms=10000),
                       lambda p:p.update(rejected=0),
                       lambda p:p.update(samples=[[.3,10,20],[.6,10,20]],sample_count=2,max_sample_gap_s=.3),
                       lambda p:p["rows"][0].update(first_ms=10.,stream_gaps_ms=[8.,7.]),
                       lambda p:p["rows"][0].update(http=429),
                       lambda p:p["rows"][0].update(e2e_ms=340.),
                       lambda p:p.update(device_used_peak=10),
                       lambda p:p["rows"][0].update(cached_tokens=51),
                       lambda p:p["rows"][0].update(output_tokens=97),
                       lambda p:p.update(completed_s=8.0),
                       lambda p:p.update(output_tokens_s=2.0),
                       lambda p:p["wake_ms"].update(p99=-.05),
                       lambda p:p.update(sample_coverage="no"),
                       lambda p:p["rows"][0].update(correct=1),
                       lambda p:p.update(load_seconds=.75),
                       lambda p:p["rows"][0].update(first_ms=.1),
                       lambda p:p["rows"][0].update(server_queue_ms=float("nan"))):
            trial=deepcopy(source)
            change(trial["phases"][0])
            with self.assertRaises(ValueError):
                validate(trial,arm.name,0,"test",tasks,cfg)

    def test_unavailable_is_counted_without_inventing_warm_wait(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.nvidia import run_pair
        arm=grid(4,1<<30)[-1]
        jobs=gpu_trace(123,4)
        with patch("research.nvidia.device",return_value={"used":40}), \
                patch("research.nvidia.isolated_worker",side_effect=RuntimeError):
            pair=run_pair(SimpleNamespace(trial_dir="stale"),arm,jobs,0,"test")
        self.assertIsNone(pair["capture_log"])
        validate(pair,arm.name,0,"test",jobs,{})
        for p in pair["phases"]:
            self.assertEqual((len(p["rows"]),p["failures"],p["credited"]),(8,8,0))
            self.assertTrue(all(r["e2e_ms"] is None for r in p["rows"]))

    def test_host_clock_must_cover_launch_and_completion(self):
        import time
        from research.nvidia import WakeTimeline
        # The old fixture had five 51 ms readings over 1.25 seconds.
        ticks=[i*.051 for i in range(1,6)]
        self.assertFalse(wake_covered(ticks,1.25))
        self.assertFalse(wake_covered([*ticks,1.35],1.25))
        self.assertFalse(wake_covered([.058,.065],.065))
        self.assertTrue(wake_covered([.051,.103,.128],.127))
        with self.assertRaises(ValueError):
            wake_delays([.051,.1,.15])
        with self.assertRaises(ValueError):
            wake_delays([.051,.05])
        with WakeTimeline(time.perf_counter()) as monitor:
            time.sleep(.16)
        self.assertGreaterEqual(monitor.ticks[-1],.159)
        self.assertEqual(monitor.finish(),monitor.ticks)
        a=grid(4,1<<30)[0]
        tasks=gpu_trace(42,4)
        pair=simulated_pair(a,0,"test",tasks)
        cold=pair["phases"][0]
        cold.update(wake_ticks_s=ticks,wake_ms=distribution(wake_delays(ticks)),wake_samples_ms=wake_delays(ticks))
        cfg=dict(concurrency=4,ram_limit_mib=8000,vram_limit_mib=8000,host_limit_ms=50,sampling_gap_s=1.)
        with self.assertRaises(ValueError):
            validate(pair,a.name,0,"test",tasks,cfg)
        cold.update(credited=0,eligible=False)
        with self.assertRaises(ValueError):
            validate(pair,a.name,0,"test",tasks,cfg)
        cold.update(wake_ticks_s=[*ticks,1.3],wake_samples_ms=wake_delays([*ticks,1.3]),
                    wake_ms=distribution(wake_delays([*ticks,1.3])))
        validate(pair,a.name,0,"test",tasks,cfg)
        cold["wake_samples_ms"][1]+=1
        with self.assertRaises(ValueError):
            validate(pair,a.name,0,"test",tasks,cfg)

    def test_preflight_rejects_more_unseen_inputs_than_exist(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.nvidia import remaining_rounds, run
        for count,width in ((2,38),(4,38),(8,18)):
            self.assertEqual(remaining_rounds(count,2),width)
            with patch("research.nvidia.device") as device:
                with self.assertRaisesRegex(ValueError,"unseen input"):
                    run(SimpleNamespace(concurrency=count,kv_mib=1024,tune_rounds=2,rounds=width+1))
                device.assert_not_called()

    def test_coverage_is_required(self):
        a = grid(2, 1<<30)[0]
        tasks = gpu_trace(450,2)
        pair = simulated_pair(a,1,"test",tasks)
        pair["phases"][1]["sample_count"]=0
        cfg = dict(concurrency=2,ram_limit_mib=1000, vram_limit_mib=1000, sampling_gap_s=1.,host_limit_ms=50)
        with self.assertRaises(ValueError):
            validate(pair, a.name, 1,"test",tasks,cfg)

    def test_real_interruption_contract_with_fake_worker(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch
        from research.nvidia import interruption
        from research.gpu_report import integrity
        arm = grid(4,1<<30)[0]
        args = SimpleNamespace(context=4096,startup_timeout=10)
        fresh = dict(sha256="a"*64,completion_tokens=3,prompt_tokens=12)
        with patch("research.nvidia.isolated_worker",side_effect=lambda *a:nullcontext((1,2,3))), \
                patch("research.nvidia.wait_ready"), \
                patch("research.direct_integrity.check_completion",return_value=fresh), \
                patch("research.direct_integrity.interrupt",side_effect=[
                    ValueError("worker did not report the requested interruption boundary"),
                    {"visible_chunks":2}]):
            data = interruption(args,arm,0)
        self.assertFalse(integrity(data,arm,0))
        for key,value in (("prompt_tokens",True),("completion_tokens",99),("prompt_tokens",4100)):
            wrong=deepcopy(data)
            wrong["fresh"][key]=value
            wrong["checks"][1]["after"][key]=value
            with self.assertRaises(ValueError):
                integrity(wrong,arm,0)
        for count in (2.5,97,True):
            wrong=deepcopy(data)
            wrong["checks"][1]["observed"]["visible_chunks"]=count
            with self.assertRaises(ValueError):
                integrity(wrong,arm,0)
        data["checks"][1]["after"] = dict(fresh,sha256="b"*64)
        with self.assertRaises(ValueError):
            integrity(data,arm,0)

    def test_memory_host_and_pair_clocks_cover_each_other(self):
        arm=grid(4,1<<30)[0]
        jobs=gpu_trace(123,4)
        cfg=dict(concurrency=4,ram_limit_mib=8000,vram_limit_mib=8000,sampling_gap_s=1.,host_limit_ms=50)
        r=simulated_pair(arm,0,"test",jobs)
        r["initial_observation_s"]=.2
        with self.assertRaisesRegex(ValueError,"duration excludes"):
            validate(r,arm.name,0,"test",jobs,cfg)
        r["elapsed_seconds"]=3
        cold=r["phases"][0]
        cold["samples"][-1][0]=1.5
        cold["max_sample_gap_s"]=.375
        with self.assertRaisesRegex(ValueError,"closing timeline"):
            validate(r,arm.name,0,"test",jobs,cfg)
        ticks=[i*.051 for i in range(1,36)]+[1.8]
        cold.update(wake_ticks_s=ticks,wake_samples_ms=wake_delays(ticks),wake_ms=distribution(wake_delays(ticks)))
        with self.assertRaisesRegex(ValueError,"duration excludes"):
            validate(r,arm.name,0,"test",jobs,cfg)

    def test_template_integrity_failure_retains_both_phases_and_stops(self):
        from contextlib import contextmanager
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch
        from research import nvidia
        arm=grid(4,1<<30)[-1]
        jobs=gpu_trace(123,4)
        phases=simulated_pair(arm,0,"test",jobs)["phases"]
        @contextmanager
        def changed(args,arm,index,stage):
            yield (1,2,3)
            nvidia.verify_template(path)
        with TemporaryDirectory() as temp:
            path=Path(temp)/"matched.jinja"
            with self.assertRaises(nvidia.TemplateChanged):
                nvidia.verify_template(path)
            path.write_text("changed during launch")
            with patch.object(nvidia,"CLOCK",side_effect=[0,2.5,3.8,5.4]), \
                    patch.object(nvidia,"device",return_value={"used":10}), \
                    patch.object(nvidia,"isolated_worker",side_effect=changed), \
                    patch.object(nvidia,"run_phase",side_effect=phases):
                pair=nvidia.run_pair(SimpleNamespace(),arm,jobs,0,"tune")
        self.assertTrue(pair["abort"])
        self.assertEqual(pair["error"],"TemplateChanged")
        self.assertEqual((pair["initial_observation_s"],pair["elapsed_seconds"]),(2.5,5.4))
        for p in pair["phases"]:
            self.assertFalse(p["eligible"])
            self.assertEqual((len(p["rows"]),p["correct"],p["credited"]),(8,1,0))
        recorded=[]
        with self.assertRaises(nvidia.TemplateChanged):
            nvidia.emit_pair(recorded.append,pair)
        self.assertEqual(recorded,[pair])
        cfg=dict(concurrency=4,ram_limit_mib=8192,vram_limit_mib=8192,sampling_gap_s=1.,host_limit_ms=50)
        validate(pair,arm.name,0,"tune",jobs,cfg)
        pair["abort"]=False
        with self.assertRaisesRegex(ValueError,"fatal"):
            validate(pair,arm.name,0,"tune",jobs,cfg)


    def test_trailing_sensor_error_retains_all_responses(self):
        from contextlib import nullcontext
        from subprocess import TimeoutExpired
        from types import SimpleNamespace
        from unittest.mock import patch
        from research import nvidia
        arm=grid(4,1<<30)[0]
        jobs=gpu_trace(123,4)
        outcomes=simulated_pair(arm,0,"test",jobs)["phases"]
        with patch.object(nvidia,"CLOCK",side_effect=[0,.1,1.4,3.0]), \
                patch.object(nvidia,"device",side_effect=[{"used":40},TimeoutExpired("sensor",8)]), \
                patch.object(nvidia,"isolated_worker",return_value=nullcontext((1,2,3))), \
                patch.object(nvidia,"run_phase",side_effect=outcomes):
            pair=nvidia.run_pair(SimpleNamespace(),arm,jobs,0,"test")
        written=[]
        nvidia.emit_pair(written.append,pair)
        self.assertEqual(written,[pair])
        self.assertEqual(pair["observation_errors"],{"after":"TimeoutExpired"})
        self.assertIsNone(pair["device_used_after"])
        self.assertEqual(sum(len(x["rows"]) for x in pair["phases"]),16)
        self.assertEqual(sum(x["correct"] for x in pair["phases"]),2)
        self.assertEqual(sum(x["credited"] for x in pair["phases"]),0)
        validate(pair,arm.name,0,"test",jobs,dict(concurrency=4,ram_limit_mib=1000,vram_limit_mib=1000,
                                                sampling_gap_s=1.,host_limit_ms=50))
        pair["abort"]=True
        final=[]
        with self.assertRaises(nvidia.IncompleteShutdown):
            nvidia.emit_pair(final.append,pair)
        self.assertEqual(final,[pair])

    def test_cold_arrivals_queue_at_client_without_resetting_clock(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from concurrent.futures import ThreadPoolExecutor
        from research import nvidia
        args=SimpleNamespace(concurrency=4,ram_mib=8000,vram_mib=8000,host_ms=50,startup_timeout=2)
        jobs=gpu_trace(914,4)
        start=nvidia.CLOCK()-.5
        def offer(port,key,job,origin,ready):
            self.assertEqual(origin,start)
            self.assertEqual(job,jobs[job["id"]])
            self.assertGreaterEqual(ready,origin+.5)
            return dict(output_tokens=1,status="complete",correct=False,first_ms=None,stream_gaps_ms=[],
                        server_queue_ms=None,e2e_ms=700.,dispatch_wait_ms=600.)
        with patch.object(nvidia,"request",side_effect=offer) as requests, \
                patch.object(nvidia,"wait_ready"),patch.object(nvidia,"group_rss",return_value=20), \
                patch.object(nvidia,"device",return_value={"used":30}), \
                patch.object(nvidia.futures,"ThreadPoolExecutor",wraps=ThreadPoolExecutor) as pool:
            p=nvidia.run_phase(args,SimpleNamespace(pid=1),jobs,"cold",start,7777,"fixture")
        pool.assert_called_once_with(max_workers=4)
        self.assertEqual((len(p["rows"]),requests.call_count),(8,8))
        self.assertGreaterEqual(len(p["samples"]),2)

    def test_decode_and_prefill_get_independent_workers(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch
        from research import nvidia, direct_integrity
        from research.gpu_report import integrity
        launches=[]
        def worker(args,arm,index,stage):
            launches.append(stage)
            return nullcontext((1,len(launches),3))
        reference=dict(sha256="a"*64,completion_tokens=3,prompt_tokens=12)
        args=SimpleNamespace(context=4096,startup_timeout=10)
        arm=grid(4,1<<30)[0]
        with patch.object(nvidia,"isolated_worker",worker),patch.object(nvidia,"wait_ready"), \
                patch.object(direct_integrity,"check_completion",return_value=reference) as controls, \
                patch.object(direct_integrity,"interrupt",side_effect=[{"prefill":2,"prompt":20},{"visible_chunks":2}]):
            data=nvidia.interruption(args,arm,1)
        self.assertTrue(integrity(data,arm,1))
        self.assertEqual(launches,["reference","interrupt-prefill","interrupt-decode"])
        self.assertEqual([call.args[0] for call in controls.call_args_list],[1,2,3])
        data["launches"].pop()
        with self.assertRaises(ValueError):
            integrity(data,arm,1)
