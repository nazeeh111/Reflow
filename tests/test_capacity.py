"""Offline workload recovery at individual token and byte boundaries."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from reflow.cli import dispatch, parser
from reflow.guidance import OBSERVED_WORKER
from reflow.models import CATALOG, GiB, MiB
from reflow.plan import Workload, estimate, local_plan

DENSE = CATALOG["qwen3-06b"]


class Capacity(unittest.TestCase):
    def test_exact_byte_margin_and_page_boundary(self):
        work = Workload(32768, 4)
        plan = local_plan(DENSE, work, "cpu", Path.cwd(), ram=4 * GiB)
        self.assertEqual(plan["fit"], "over-budget")
        self.assertEqual(plan["ram_margin"], -13_122_248_704)
        self.assertEqual(plan["estimated_slot_limit"], 0)
        self.assertEqual(plan["estimated_context_limit"], 4096)
        retry = replace(work, context=4096)
        fit = estimate(DENSE, retry, 4 * GiB)
        self.assertEqual(fit["kv"], 28 * 8 * 128 * 2 * 2 * 4096 * 4)
        self.assertEqual(fit["ram_margin"], 31_088_640)
        self.assertEqual(fit["fit"], "likely")
        self.assertEqual(estimate(DENSE, replace(retry, context=4097), 4 * GiB)["fit"], "over-budget")
        needed = fit["ram_needed"] + retry.reserve
        for difference, limit in ((-1, 3840), (0, 4096), (1, 4096)):
            result = local_plan(DENSE, retry, "cpu", Path.cwd(), ram=needed + difference)
            self.assertEqual(result["ram_margin"], difference)
            self.assertEqual(result["estimated_context_limit"], limit)
            self.assertIsNone(result["vram_margin"])
            self.assertIsNone(result["disk_margin"])

    def test_both_limits_match_explicit_sweep(self):
        # Non-page-aligned model maximum and prefill floor. The sweep checks
        # every page end and the true cap, not just powers of two.
        work = Workload(3073, 3, 513, 300 * MiB)
        for model in CATALOG.values():
            spec = {**model, "context": 5377}
            for device in ("cpu", "metal", "cuda"):
                for size in (1, 3, 5, 8):
                    ram, vram = size * GiB, size * GiB // 2
                    result = local_plan(spec, work, device, Path.cwd(), ram, vram)
                    if result["fit"] == "unknown":
                        self.assertIsNone(result["estimated_context_limit"])
                        continue

                    pages = [*range(768, spec["context"], 256), spec["context"]]
                    for field, key, values in (("context", "estimated_context_limit", pages),
                                               ("concurrency", "estimated_slot_limit", range(1, 33))):
                        feasible = []
                        for n in values:
                            other = replace(work, **{field: n})
                            if estimate(spec, other, ram, vram, device)["fit"] == "likely":
                                feasible.append(n)
                        self.assertEqual(result[key], max(feasible, default=0))
        too_large = replace(work, prefill=2500)
        limited = local_plan({**DENSE, "context": 2048}, too_large, "cpu", Path.cwd(), 32 * GiB)
        self.assertEqual(limited["estimated_context_limit"], 0)

    def test_independent_reserves_and_disk_margin(self):
        work = Workload(reserve=128 * MiB)
        seen = estimate(DENSE, work, 8 * GiB, 6 * GiB, "cuda", disk=100)
        self.assertEqual(seen["fit"], "over-budget")
        self.assertEqual(seen["disk_margin"], 100 - DENSE["max_bytes"])
        self.assertEqual(seen["ram_margin"], 8 * GiB - seen["ram_needed"] - work.reserve)
        self.assertEqual(seen["vram_margin"], 6 * GiB - seen["vram_needed"] - 256 * MiB)
        self.assertIsNone(estimate(DENSE, work, 8 * GiB, 6 * GiB, "metal")["vram_margin"])

    def test_unknown_stays_unknown_for_the_whole_comparison(self):
        with tempfile.TemporaryDirectory() as home:
            for device in ("cpu", "cuda"):
                args = parser().parse_args(["--home", home, "compare", "--device", device])
                with (patch("reflow.cli.available_ram", return_value=None) as ram,
                      patch("reflow.cli.gpu_info", return_value=None) as gpu,
                      patch("reflow.plan.available_ram", side_effect=AssertionError("retried RAM")),
                      patch("reflow.plan.gpu_info", side_effect=AssertionError("retried VRAM")),
                      redirect_stdout(io.StringIO()) as stream):
                    dispatch(args)
                ram.assert_called_once_with()
                self.assertEqual(gpu.call_count, int(device == "cuda"))
                result = json.loads(stream.getvalue())
                self.assertIsNone(result["codex_candidate"])
                self.assertEqual(len(result["models"]), len(CATALOG))
                for model in result["models"]:
                    self.assertEqual(model["fit"], "unknown")
                    for field in ("ram_margin", "vram_margin", "estimated_slot_limit", "estimated_context_limit"):
                        self.assertIsNone(model[field])

    def test_partial_snapshot_keeps_the_known_margin_without_reprobing(self):
        work = Workload(4096, 4)
        with (patch("reflow.plan.available_ram", side_effect=AssertionError("retried RAM")),
              patch("reflow.plan.gpu_info", side_effect=AssertionError("retried VRAM"))):
            for ram, vram in ((8 * GiB, None), (None, 8 * GiB)):
                result = local_plan(DENSE, work, "cuda", Path.cwd(), ram, vram, read_memory=False)
                self.assertEqual(result["fit"], "unknown")
                self.assertEqual(result["ram_margin"] is None, ram is None)
                self.assertEqual(result["vram_margin"] is None, vram is None)
                self.assertIsNone(result["estimated_context_limit"])
                self.assertIsNone(result["estimated_slot_limit"])

    def test_worker_mismatch_withholds_advice_without_changing_capacity(self):
        with (tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"REFLOW_BIN": ""}),
              patch("reflow.plan.shutil.disk_usage") as disk,
              patch("reflow.cli.executable", return_value=Path(home) / "inert"),
              patch("reflow.cli.digest", side_effect=[OBSERVED_WORKER, "0" * 64, OSError])):
            disk.return_value.free = 32 * GiB
            args = parser().parse_args(["--home", home, "compare", "--ram-mib", "16384"])
            capacities = []
            for suggestion in ("qwen35-4b", None, None):
                with redirect_stdout(io.StringIO()) as output:
                    dispatch(args)
                result = json.loads(output.getvalue())
                self.assertEqual(result["codex_candidate"], suggestion)
                row = next(r for r in result["models"] if r["name"] == "qwen35-4b")
                self.assertEqual(row["fit"], "likely")
                capacities.append((row["ram_margin"], row["estimated_context_limit"], row["estimated_slot_limit"]))
            self.assertEqual(len(set(capacities)), 1)

    def test_known_mac_uncertainty_is_preserved(self):
        spec = CATALOG["qwen35-08b"]
        work = Workload()
        minimum = estimate(spec, work, None)["ram_needed"] + work.reserve
        with patch("reflow.plan.platform.system", return_value="Darwin"):
            plan = local_plan(spec, work, "cpu", Path.cwd(), minimum + 1)
            self.assertEqual(plan["ram_margin"], 1)
            self.assertEqual(plan["fit"], "unknown")
            self.assertIsNone(plan["estimated_context_limit"])
            self.assertIsNone(plan["estimated_slot_limit"])

    def test_launch_row_limits_are_independent_of_free_memory(self):
        spec=CATALOG["qwen35-4b"]
        for device,limit in (("cpu",512),("metal",4096),("cuda",4096)):
            for step in (limit-1,limit,limit+1):
                w=Workload(8192,2,step)
                plan=local_plan(spec,w,device,Path.cwd(),64*GiB,64*GiB)
                self.assertEqual(plan["engine_prefill_limit"],limit)
                self.assertEqual(plan["fit"],"likely" if step<=limit else "over-budget")
                if step>limit:
                    self.assertGreater(plan["ram_margin"],0)
                    self.assertEqual((plan["estimated_context_limit"],plan["estimated_slot_limit"]),(0,0))
                    self.assertIn(str(limit),plan["reasons"][0])
        for spec in (DENSE,dict(spec,engine="llama",portable=True)):
            plan=estimate(spec,Workload(8192,1,1024),64*GiB)
            self.assertEqual(plan["fit"],"likely")
            self.assertIsNone(plan["engine_prefill_limit"])

    def test_cannot_download_an_impossible_launch_even_with_unknown_override(self):
        with tempfile.TemporaryDirectory() as home, patch("reflow.cli.Library.install") as install:
            args=parser().parse_args(["--home",home,"fetch","qwen35-4b","--prefill","1024",
                                      "--context","4096","--allow-unknown","--accept-license","Apache-2.0"])
            with redirect_stdout(io.StringIO()) as output, self.assertRaisesRegex(ValueError,"preflight"):
                dispatch(args)
            plan=json.loads(output.getvalue())
            self.assertEqual(plan["fit"],"over-budget")
            self.assertEqual(plan["engine_prefill_limit"],512)
            install.assert_not_called()
            self.assertFalse(any(p.is_file() for p in Path(home).rglob("*")))
