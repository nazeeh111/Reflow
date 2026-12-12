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
