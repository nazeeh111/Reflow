"""Test offline workload advice against exact recorded artifacts."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reflow.cli import dispatch, parser
from reflow.guidance import PROBES, observation
from reflow.models import CATALOG


class Advice(unittest.TestCase):
    def test_evidence_follows_digest_only(self):
        self.assertIsNone(observation("0"*64))
        self.assertEqual(set(PROBES),{spec["sha256"] for spec in CATALOG.values()})
        root = Path(__file__).resolve().parents[1]
        for sha in PROBES:
            info = observation(sha)
            records = list(map(json.loads,(root / info["source"]).read_bytes().splitlines()))
            head = records[0]
            self.assertEqual((head["weights"],head["context"],head["concurrency"]),(sha,32768,1))
            attempts = [r for r in records if r.get("test")=="disconnected-codex"]
            if head["model"] == "qwen35-08b":
                tools = [r for r in records if r.get("test") == "tools"]
                self.assertEqual([r["passed"] for r in tools],[False]*3)
            elif head["model"] == "qwen3-06b":
                self.assertFalse(any(r["file_observed"] for r in attempts))
            elif head["model"] == "qwen35-4b":
                self.assertIn(f'{sum(x["correct"] for x in attempts)}/{len(attempts)}',info["summary"])
                repeats = [list(map(json.loads,(root/f"evidence/agent/qwen35-4b-confirm-{n}.jsonl").read_bytes().splitlines()))
                           for n in range(1,4)]
                self.assertTrue(all(r[0]["weights"] == sha for r in repeats))
                self.assertIn(f'{sum(r[-2]["correct"] for r in repeats)}/3', info["summary"])
            else:
                self.assertIn(f'{sum(x["correct"] for x in attempts)} of {len(attempts)}',info["summary"])

    def test_exclude_unknown_different_or_oversized(self):
        with tempfile.TemporaryDirectory() as d, patch("urllib.request.build_opener",side_effect=AssertionError):
            def choose(*args):
                config = parser().parse_args(["--home",d,"compare",*args])
                with patch("sys.stdout",io.StringIO()) as stream:
                    dispatch(config)
                    result = json.loads(stream.getvalue())
                self.assertEqual(len(result["models"]),4)
                return result["codex_candidate"]
            self.assertEqual(choose("--ram-mib","16384"),"qwen35-4b")
            self.assertIsNone(choose("--ram-mib","4096"))
            self.assertIsNone(choose("--ram-mib","65536","--concurrency","2"))
            self.assertIsNone(choose("--device","cuda","--ram-mib","65536","--vram-mib","32768"))
            with patch("reflow.cli.available_ram",return_value=None), patch("reflow.plan.available_ram",return_value=None):
                self.assertIsNone(choose())
            self.assertFalse(list(Path(d).rglob("*.gguf")))

    def test_smaller_installed_workload_still_requires_real_headroom(self):
        from tools.installed import workload_options
        from reflow.plan import estimate, Workload
        calls = []
        free = 3_600_000_000
        def launch(*argv):
            calls.append(argv)
            self.assertNotIn("--ram-mib",argv)
            self.assertNotIn("--allow-unknown",argv)
            args = parser().parse_args(list(argv))
            work = Workload(args.context,args.concurrency,args.prefill,args.reserve_mib*1024*1024)
            return json.dumps(estimate(CATALOG[args.name],work,free))
        with patch("sys.stdout",io.StringIO()):
            p, options = workload_options(launch,"qwen35-08b","darwin")
            self.assertEqual(p["fit"],"likely")
            self.assertIn("1024",options)
            self.assertEqual(p["workload"]["prefill"],16)
            self.assertEqual(p["workload"]["reserve"],384*1024*1024)
            self.assertEqual(len(calls),1)
            self.assertEqual(options,workload_options(launch,"qwen35-08b","darwin",portable=True)[1])
            self.assertEqual(len(calls),2)
            free = 1024
            with self.assertRaises(RuntimeError):
                workload_options(launch,"qwen35-08b","darwin")

    def test_hosted_diagnostics_omit_credentials_and_paths(self):
        from tools.installed import startup_reason
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            log = "secret test\nkey="+"e"*64+"\n/fixture/home/folder invalid startup size 64\n"
            (p/"startup-worker.log").write_text(log)
            public="\n".join(startup_reason(p))
            self.assertNotIn("secret test",public)
            self.assertNotIn("e"*64,public)
            self.assertNotIn("/fixture/",public)
            self.assertIn("size 64",public)

    def test_only_a_measured_capacity_failure_can_be_reported_as_such(self):
        from tools.installed import capacity_exit
        memory = "reflow: cannot admit workload: RAM or host reserve exceeded"
        planning = "execution planning in host-ram: 1413845488 bytes are required but 1392050176 are available"
        from reflow.plan import MAC_MARGIN_REASON
        self.assertTrue(capacity_exit(1, memory+"\n", []))
        self.assertTrue(capacity_exit(1, "reflow: cannot admit workload: " + MAC_MARGIN_REASON, []))
        self.assertFalse(capacity_exit(1, "different error: " + MAC_MARGIN_REASON, []))
        self.assertTrue(capacity_exit(1, "", [planning]))
        self.assertFalse(capacity_exit(1, "wrong model", []))
        self.assertFalse(capacity_exit(2, memory, [planning]))
        self.assertFalse(capacity_exit(1, "", ["execution planning in host-ram: invalid weights"]))
