"""Fit uncertainty on a measured Mac CPU path must survive CLI dispatch."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reflow.cli import dispatch, parser
from reflow.engine import select_backend
from reflow.models import CATALOG, MiB
from reflow.plan import Workload, estimate, local_plan


class MarginalMac(unittest.TestCase):
    @patch("reflow.plan.platform.system",return_value="Darwin")
    def test_known_launch_band_has_both_refusals_and_successes(self, _system):
        observations = json.loads((Path(__file__).resolve().parents[1]/"evidence/mac/admission.json").read_bytes())
        spec = CATALOG[observations["model"]]
        self.assertEqual(spec["sha256"],observations["sha256"])
        rows = observations["readings"]
        self.assertEqual(sum(r["launch"]=="ready" for r in rows),2)
        self.assertEqual(sum(r["launch"]=="native_refusal" for r in rows),3)
        self.assertEqual(sum(r["launch"]=="startup_refusal" for r in rows),1)
        for r in rows:
            with self.subTest(job=r["job"]):
                if r["native_required"] is not None:
                    self.assertGreater(r["native_required"], r["native_available"])
                work = Workload(r["context"],1,r["prefill"],r["reserve_mib"]*MiB)
                result = local_plan(spec,work,"cpu",Path.cwd(),ram=r["ram_available"])
                self.assertEqual(result["ram_needed"],r["ram_needed"])
                self.assertEqual(result["fit"],"unknown")
                self.assertIsNone(result["estimated_slot_limit"])
                self.assertEqual(estimate(select_backend(spec,"cpu",True),work,r["ram_available"])["fit"],"likely")

    def test_boundary_does_not_override_over_budget_or_change_other_paths(self):
        spec = CATALOG["qwen35-08b"]
        w = Workload(1024,1,16,384*MiB)
        threshold = estimate(spec,w,None)["ram_needed"] + w.reserve
        with patch("reflow.plan.platform.system",return_value="Darwin"):
            self.assertEqual(estimate(spec,w,threshold-1)["fit"],"over-budget")
            self.assertEqual(estimate(spec,w,threshold)["fit"],"unknown")
            self.assertEqual(estimate(spec,w,threshold+256*MiB-1)["fit"],"unknown")
            self.assertEqual(estimate(spec,w,threshold+256*MiB)["fit"],"likely")
            self.assertEqual(estimate(spec,w,threshold,disk=1)["fit"],"over-budget")
            self.assertEqual(estimate(dict(spec,sha256="a"*64),w,threshold)["fit"],"likely")
        with patch("reflow.plan.platform.system",return_value="Linux"):
            self.assertEqual(estimate(spec,w,threshold)["fit"],"likely")

    def test_unchanged_file_stops_before_fetch_on_uncertain_mac(self):
        with tempfile.TemporaryDirectory() as folder, patch("reflow.plan.platform.system",return_value="Darwin"), \
                patch("reflow.plan.available_ram",return_value=3_336_847_360), \
                patch("reflow.models.Library.install",side_effect=AssertionError("download started")):
            args = parser().parse_args(["--home",folder,"fetch","qwen35-08b","--accept-license","Apache-2.0",
                                        "--context","1024","--concurrency","1","--prefill","16","--reserve-mib","384"])
            with contextlib.redirect_stdout(io.StringIO()) as stream:
                with self.assertRaisesRegex(ValueError,"stopped by preflight"):
                    dispatch(args)
            result = json.loads(stream.getvalue())
            self.assertEqual(result["fit"],"unknown")
            self.assertIn("Portable CPU", result["reasons"][0])
