from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reflow.cli import describe
from reflow.plan import Workload
from reflow.models import CATALOG, GiB


class Plans(unittest.TestCase):
    def test_cpu_startup_is_included_in_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            for concurrency in (1, 2):
                plan = describe(Path(tmp), "qwen35-08b", Workload(4096, concurrency), "cpu", ram=3*GiB)
                self.assertEqual(plan["fit"], "over-budget")
                self.assertGreaterEqual(plan["ram_needed"], 2756075520)
                self.assertEqual(plan["ram_needed"], plan["ram_without_startup_allowance"]
                                 + plan["startup_allowance"])
            other = describe(Path(tmp), "qwen3-06b", Workload(), "cpu", ram=3*GiB)
            self.assertEqual(other["startup_allowance"], 0)

    def test_distinct_models_and_memory_limits(self):
        self.assertEqual(len(CATALOG), len({spec["sha256"] for spec in CATALOG.values()}))
        with tempfile.TemporaryDirectory() as tmp, patch("urllib.request.urlopen", side_effect=AssertionError):
            for name, kv in (("qwen35-08b", 12288), ("qwen35-2b", 12288), ("qwen35-4b", 32768)):
                plan = describe(Path(tmp), name, Workload(32768, 4), "cpu", ram=16*GiB)
                self.assertEqual(plan["kv"], kv * 32768 * 4)
                self.assertEqual(plan["fit"], "likely")
                self.assertIsNone(plan["speed_prediction"])
                self.assertIsNone(plan["calibration"])
                self.assertEqual(plan["license"], "Apache-2.0")
            plan = describe(Path(tmp), "qwen35-4b", Workload(32768, 4), "cuda", ram=16*GiB, vram=6*GiB)
            self.assertEqual(plan["fit"], "over-budget")
            self.assertFalse(any(Path(tmp).rglob("*.gguf")))

    def test_slot_ceiling_uses_one_memory_snapshot_and_does_not_guess(self):
        with tempfile.TemporaryDirectory() as tmp:
            def plan(n=8):
                return describe(Path(tmp), "qwen3-06b", Workload(4096,n), "cpu")
            with patch("reflow.plan.available_ram", return_value=None):
                self.assertIsNone(plan()["estimated_slot_limit"])
            with patch("reflow.plan.available_ram", return_value=4*GiB) as read:
                result = plan()
                read.assert_called_once()
                count = result["estimated_slot_limit"]
                self.assertTrue(0 < count < 8)
                self.assertEqual(plan(count)["fit"],"likely")
                self.assertEqual(plan(count+1)["fit"],"over-budget")

class DeviceVisibility(unittest.TestCase):
    inventory=("0, GPU-00000000-1111-4444-8444-000000000000, A, 22528, 24576, test\n"
               "1, GPU-11111111-1111-4444-8444-111111111111, B, 2048, 4096, test\n")

    def test_cuda_visibility_and_one_device_budget(self):
        import os
        from reflow.plan import gpu_info
        with patch("reflow.plan.shutil.which",return_value="nvidia-smi"), \
                patch("reflow.plan.subprocess.check_output",return_value=self.inventory) as query, \
                patch.dict(os.environ):
            os.environ.pop("CUDA_VISIBLE_DEVICES",None)
            self.assertIsNone(gpu_info())
            self.assertNotIn("--id=0",query.call_args.args[0])
            query.return_value=self.inventory.splitlines()[0]
            self.assertEqual(gpu_info()["free"],22*GiB)
            query.return_value=self.inventory
            for mask in ("","-1","0,1","2","MIG-GPU-11/1/2","GPU-999999"):
                os.environ["CUDA_VISIBLE_DEVICES"]=mask
                self.assertIsNone(gpu_info(),mask)
            for mask in ("1","GPU-11111111","GPU-11111111-1111-4444-8444-111111111111"):
                os.environ["CUDA_VISIBLE_DEVICES"]=mask
                self.assertEqual(gpu_info(),dict(name="B",free=2*GiB,total=4*GiB,driver="test"))
            os.environ["CUDA_VISIBLE_DEVICES"]="GPU-11111111"
            query.return_value=self.inventory.replace("GPU-00000000","GPU-11111111")
            self.assertIsNone(gpu_info())
            for bad in ("8192","-1","[N/A]"):
                query.return_value=self.inventory.replace("2048",bad)
                self.assertIsNone(gpu_info())

    def test_compare_keeps_one_snapshot_and_preflight_blocks_the_smaller_card(self):
        import os
        from reflow import cli
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,CUDA_VISIBLE_DEVICES="1"), \
                patch("reflow.plan.shutil.which",return_value="nvidia-smi"), \
                patch("reflow.plan.subprocess.check_output",return_value=self.inventory) as read, \
                patch("reflow.plan.available_ram",return_value=16*GiB), \
                patch("reflow.cli.emit") as output,patch("reflow.cli.Library.install") as install:
            def call(*args):
                cli.dispatch(cli.parser().parse_args(["--home",root,*args,"--device","cuda",
                                                       "--context","32768","--concurrency","4"]))
            with self.assertRaisesRegex(ValueError,"download stopped"):
                call("fetch","qwen35-4b","--accept-license","Apache-2.0")
            install.assert_not_called()
            self.assertEqual(output.call_args.args[0]["fit"],"over-budget")
            read.reset_mock()
            read.return_value=""
            call("compare","--ram-mib","16384")
            read.assert_called_once()
            rows=output.call_args.args[0]["models"]
            self.assertTrue(all(row["fit"]=="unknown" and row["estimated_slot_limit"] is None for row in rows))
            call("plan","qwen35-4b","--ram-mib","16384","--vram-mib","22528")
            self.assertEqual(output.call_args.args[0]["fit"],"likely")
            read.assert_called_once()
