"""In-memory accounting fixtures, never performance results."""
from dataclasses import asdict
import unittest

from reflow.models import CATALOG
from research.measure import identity
from research.gpu_report import summarize, validate
from research.nvidia import ENGINE_SHA, VLLM, check_body, comparators, draw, gpu_trace, grid


def simulated_pair(arm, index, stage, tasks):
    rows = []
    for j in tasks:
        rows.append(dict(id=j["id"], budget_ms=j["budget_ms"], e2e_ms=20.0,
                         correct=False, status="rejected"))
    answer = [str(tasks[0]["expected"]), []]
    rows[0].update(status="complete", correct=True, answer=answer, output_hash=identity(answer),
                   tool_ids=[], input_tokens=50, cached_tokens=0)
    phases = [dict(phase=s, rows=rows, eligible=True, credited=1, on_time=1, correct=1,
                   failures=len(rows)-1, sample_coverage=True, sample_count=12, max_sample_gap_s=.3,
                   process_group_rss_peak=10, device_used_peak=20, wake_ms={"n":5,"p99":1},
                   elapsed_seconds=.4) for s in ("cold","warm")]
    return dict(arm=arm.name, index=index, stage=stage, workload=identity(tasks), phases=phases,
                error=None, elapsed_seconds=1.0, device_used_after=4)


class GPUAccounting(unittest.TestCase):
    def test_in_memory_ledger_never_authorizes_a_claim(self):
        candidates = grid(2,1<<30)
        config = dict(magnitude_pin=ENGINE_SHA, vllm=VLLM, weights=CATALOG["qwen35-08b"]["sha256"],
                      rounds=5, tuning_repeats=2, integrity_repeats=3, sampling_gap_s=1., gpu={"name":"GeForce test fixture"},
                      concurrency=2,cache_ceiling=1<<30,ram_limit_mib=8000,vram_limit_mib=8000,
                      host_limit_ms=50,grid=[asdict(a) | {"name":a.name} for a in candidates])
        data = [dict(configuration=config,id=identity(config))]
        seen = set()
        for i in range(2):
            tasks = gpu_trace(100+i,2)
            seen.update(identity(j["body"]) for j in tasks)
            data.append(dict(tune_seed=100+i,jobs=tasks))
            data.extend(simulated_pair(a,i,"tune",tasks) for a in candidates[::(-1 if i%2 else 1)])
        winners = {k:v[0] for k,v in comparators(candidates).items()}
        data.append(dict(frozen={k:a.name for k,a in winners.items()},tuning_seconds=2*len(candidates)))
        order = list(dict.fromkeys([candidates[0],*winners.values()]))
        for a in order:
            for j in range(3):
                ref = dict(sha256="1"*64,completion_tokens=5,prompt_tokens=55)
                probe = check_body(f"Interruption check {j}. " + "Local test. " * 32
                                   + "Write only the numbers 1 to 5, separated by commas.")
                checks = [dict(boundary="prefill",observed={"prefill":5,"prompt":12},after=ref),
                          dict(boundary="decode",observed={"visible_chunks":2},after=ref)]
                data.append(dict(integrity=a.name,repeat=j,checks=checks,seconds=10,
                                 fresh=ref,probe=identity(probe)))
        for i in range(5):
            seed,tasks = draw(seen,2)
            data.append(dict(held_out_seed=seed,jobs=tasks))
            data.extend(simulated_pair(arm,i,"test",tasks) for arm in order[::(-1 if i%2 else 1)])
        data.append(dict(finished=True,artifacts_unchanged=True,review_needed=["synthetic"]))
        result = summarize(data)
        self.assertFalse(result["gain_claim"])
        self.assertEqual(result["performance"][candidates[0].name]["cold"]["rejected"],35)
        self.assertEqual(result["comparisons"]["stock to reflow"]["warm"]["paired_95"],[0,0])
        data[-2]["phases"][0]["max_sample_gap_s"] = 30.
        with self.assertRaises(ValueError):
            summarize(data)

    def test_coverage_is_required(self):
        a = grid(2, 1<<30)[0]
        tasks = gpu_trace(450,2)
        pair = simulated_pair(a,1,"test",tasks)
        pair["phases"][1]["sample_count"]=0
        cfg = dict(ram_limit_mib=1000, vram_limit_mib=1000, sampling_gap_s=1.,host_limit_ms=50)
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
        data["checks"][1]["after"] = dict(fresh,sha256="b"*64)
        with self.assertRaises(ValueError):
            integrity(data,arm,0)
