import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from tools.report import render


class TestReport(unittest.TestCase):
    def test_stopped_ledger_is_exportable_for_both_prefill_studies(self):
        from research.prefill import design, stopped
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for mode in (False, True):
                spec, _, arms = design(mode)
                path = folder / (spec["study"] + ".jsonl")
                raw = (json.dumps(stopped(arms, 0)) + "\n").encode()
                path.write_bytes(raw)
                out = io.StringIO()
                render(folder, out)
                self.assertIn(hashlib.sha256(raw).hexdigest(), out.getvalue())
                self.assertIn(f"END_LEDGER {path.name} 1", out.getvalue())

    def test_public_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            raw = (json.dumps(dict(test="a" * 6000)) + "\n").encode()
            path = folder / "observations.jsonl"
            path.write_bytes(raw)
            (folder / "private.log").write_text("do not log")
            out = io.StringIO()
            render(folder, out)
            first, *data, last = out.getvalue().splitlines()
            self.assertIn(hashlib.sha256(raw).hexdigest(), first)
            self.assertEqual(last, "END_LEDGER observations.jsonl 1")
            self.assertEqual("".join(s.split(" ", 3)[3] for s in data)+"\n", raw.decode())
            for line in ('{"test":1,"key":"s"}', '{"test":"Bearer x"}',
                         '{"test":"::warning::"}', '{"test":"/home/unexpected"}',
                         '{"test":{"session":"abc"}}', '{"unknown":"x"}'):
                path.write_bytes((line + "\n").encode())
                with self.assertRaises(ValueError):
                    render(folder, out)
