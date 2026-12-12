from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reflow.cli import describe
from reflow.plan import Workload
from reflow.models import CATALOG, GiB


class Plans(unittest.TestCase):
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
