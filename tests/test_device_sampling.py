from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research.measure import identity
from research.nvidia import Sample, capture_report, draw, gpu_trace, tokenizer_identity


class DeviceControls(unittest.TestCase):
    def test_consistent_gpu_workloads(self):
        used = {identity(x["body"]) for i in (100,101) for x in gpu_trace(i, 4)}
        for _ in range(5):
            before=used.copy()
            seed, work = draw(used, 4)
            self.assertEqual(work, gpu_trace(seed,4,exclude=before))
            self.assertTrue(all(t["body"]["chat_template_kwargs"] == {"enable_thinking": False} for t in work))
        self.assertEqual(len(used), 40+len({identity(x["body"]) for i in (100,101) for x in gpu_trace(i,4)}))

    def test_sampling_without_replacement_reaches_capacity(self):
        from research.nvidia import remaining_rounds
        for count in (2,4,8):
            seen={identity(x["body"]) for i in (100,101) for x in gpu_trace(i,count)}
            for _ in range(remaining_rounds(count,2)):
                used=seen.copy()
                seed,work=draw(seen,count)
                self.assertEqual(work,gpu_trace(seed,count,exclude=used))
                self.assertTrue(all(identity(t["body"]) not in used for t in work))
            self.assertEqual(len(seen),320)
            with self.assertRaisesRegex(ValueError,"exhausted"):
                draw(seen,count)

    def test_capture_estimate_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trial.log"
            self.assertIsNone(capture_report(path))
            path.write_text("no capture observation\n")
            self.assertIsNone(capture_report(path))
            path.write_text("INFO Graph capturing finished in 4 secs, took 0.50 GiB\n")
            self.assertEqual(capture_report(path), [{"rounded_seconds":4.0,"reported_gib":.50}])

    def test_gpu_coverage_both_boundaries_and_stalled_sampler(self):
        a = Sample(99)
        a.readings = [(1.2,10,1),(1.3,15,2)]
        self.assertTrue(a.covered(1, 1.25))
        self.assertFalse(a.covered(1, 1.4))
        self.assertFalse(a.covered(0, 1.2))
        a.readings.append((3,10,3))
        self.assertFalse(a.covered(1, 2.6))
        with patch("research.nvidia.device", side_effect=PermissionError), patch("research.nvidia.group_rss",return_value=10):
            a.take()
        self.assertEqual(a.error, "PermissionError")
        self.assertFalse(a.covered(1.1,1.2))

    def test_reject_nested_code_configuration(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "tokenizer.json").write_text('{"vocab":{"auto_map":1}}')
            self.assertEqual(len(tokenizer_identity(path)),64)
            (path / "config.json").write_text('{"nested":{"trust_remote_code":true}}')
            with self.assertRaises(ValueError):
                tokenizer_identity(path)
