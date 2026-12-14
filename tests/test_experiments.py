import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from research.nvidia import command, grid, grade, select, tokenizer_identity, trace
from research.paired import Setup, jobs, rank, analysis
from research.measure import identity


class Experiments(unittest.TestCase):
    def test_grid_uses_same_local_file(self):
        arms = grid(4, 1 << 30)
        self.assertEqual(len(arms), len({arm.name for arm in arms}))
        args = SimpleNamespace(weights="same.gguf", tokenizer="local-tokenizer",projector=Path("aux.mmproj.gguf"),
                               stock="stock", reflow="patched", context=4096,
                               tuning_seconds=15, trial_dir=Path("work"))
        variants = set()
        for arm in arms:
            cmd = command(arm, args, 11008)
            self.assertIn("same.gguf", cmd)
            self.assertIn("4096", cmd)
            self.assertNotIn("--trust-remote-code", cmd)
            self.assertIn("127.0.0.1", cmd)
            if arm.engine == "vllm":
                self.assertEqual(cmd[2],"vllm.entrypoints.launchers.api_server.entry")
                self.assertEqual(Path(cmd[cmd.index("--chat-template")+1]),args.trial_dir/"matched.jinja")
                self.assertEqual(cmd[cmd.index("--hf-config-path")+1],"local-tokenizer")
                self.assertEqual(json.loads(cmd[cmd.index("--model-loader-extra-config")+1]),
                                 {"mm_proj":str(args.projector)})
                self.assertIn("--language-model-only",cmd)
                self.assertIn("--enable-prompt-tokens-details",cmd)
                self.assertEqual("--enforce-eager" in cmd, arm.capture is False)
                if arm.capture is None:
                    self.assertIn('"cudagraph_mode": "NONE"', cmd[cmd.index("--compilation-config")+1])
                self.assertEqual(cmd[cmd.index("--tool-call-parser")+1], "qwen3_coder")
                variants.add((arm.capture, arm.prefix))
        self.assertEqual(len(variants), 6)
        self.assertEqual(len(arms), 57)

    def test_no_winner_when_every_request_is_refused(self):
        arm = grid(2, 1<<30)[0]
        phase = dict(eligible=True, credited=0, correct=0, rows=[dict(status="rejected")])
        trial = dict(arm=arm.name, error=None, phases=[phase,phase], elapsed_seconds=.05)
        self.assertIsNone(select([trial], [arm]))

    def test_tokenizer_code_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            (path / "tokenizer.json").write_text("{}")
            self.assertEqual(len(tokenizer_identity(path)), 64)
            (path / "config.json").write_text('{"model_type":"wrong"}')
            with self.assertRaises(ValueError):
                tokenizer_identity(path)
            (path / "config.json").write_text('{"model_type":"qwen3_5","trust_remote_code":true}')
            with self.assertRaises(ValueError):
                tokenizer_identity(path)
            (path / "config.json").write_text('{"model_type":"qwen3_5"}')
            self.assertEqual(len(tokenizer_identity(path)),64)
            (path / "module.py").write_text("pass")
            with self.assertRaises(ValueError):
                tokenizer_identity(path)

    def test_exact_checks(self):
        for item in trace(776, 4):
            n = item["expected"]
            response = {"calls": [], "text": str(n)}
            if item["mode"] == "tools":
                response["calls"].append(dict(name="lookup", arguments={"n": n}))
            elif item["mode"] == "schema":
                response["text"] = '{"n":'+str(n)+'}'
            self.assertTrue(grade(response, item))
            self.assertFalse(grade(response, dict(item, expected=n+1)))

    def test_tuning_does_not_select_fast_invalid_work(self):
        a, b = Setup("stock", 128, 1, None), Setup("reflow", 256, 2, 1)
        trials = [dict(name=a.name, failure=None, phases=[
                    dict(eligible=False, credited=10, correct=10, elapsed_s=.01)]),
                  dict(name=b.name, failure=None, phases=[
                    dict(eligible=True, credited=3, correct=4, elapsed_s=1)])]
        self.assertEqual(rank([a, b], trials), b)
        self.assertIsNone(rank([a], trials))

    def test_cpu_workloads_and_denominator(self):
        self.assertEqual(jobs(501, "fixed"), jobs(501, "fixed"))
        self.assertNotEqual(jobs(501, "fixed"), jobs(502, "fixed"))
        meta = {"rounds": 5, "model": "fixed"}
        with self.assertRaisesRegex(ValueError, "incomplete pairing"):
            analysis([{"configuration": meta, "id": identity(meta)}, {"finalists": ["a","b"]},
                      {"verified_end": True}])
