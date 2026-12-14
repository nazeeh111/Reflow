"""No network access or weights required for these failure cases."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reflow.models import _gguf_directory, digest, inspect_gguf
from research import gpu_inputs as inputs
from tests.test_store import fixture
from tools.check_gpu_inputs import reconcile, stage


class GPUInputs(unittest.TestCase):
    def test_projector_is_research_data_only(self):
        with TemporaryDirectory() as folder:
            p = Path(folder)/"mmproj.gguf"
            p.write_bytes(fixture(arch="clip"))
            self.assertEqual(_gguf_directory(p,{"clip"})[2],{"tensor"})
            with self.assertRaisesRegex(ValueError,"unsupported model"):
                inspect_gguf(p)
            p.write_bytes(p.read_bytes()[:-1])
            with self.assertRaisesRegex(ValueError,"truncated"):
                _gguf_directory(p,{"clip"})

    def test_changed_source_never_parsed(self):
        with TemporaryDirectory() as folder:
            p = Path(folder)/"adapter.py"
            p.write_text("not Python")
            with self.assertRaisesRegex(ValueError,"unverified"):
                inputs.rules(p)
            with patch.dict(inputs.SOURCES,{inputs.ADAPTER:digest(p)},clear=True):
                q = Path(folder)/inputs.ADAPTER
                q.parent.mkdir(parents=True)
                q.write_bytes(p.read_bytes())
                self.assertEqual(inputs.sources(Path(folder)),q)
                q.write_text("a different file")
                with self.assertRaisesRegex(ValueError,"source mismatch"):
                    inputs.sources(Path(folder))

    def test_name_mapping_requires_all_inputs_and_no_collisions(self):
        rule = ({"attn.":"self_attn."},{"blk.":"model.language_model.layers."})
        names = inputs.map_names(["blk.0.attn.weight"],rule)
        self.assertEqual(names["blk.0.attn.weight"],"model.language_model.layers.0.self_attn.weight")
        with self.assertRaisesRegex(ValueError,"unmapped"):
            inputs.map_names(["other.weight"],rule)
        with self.assertRaisesRegex(ValueError,"duplicate"):
            inputs.map_names(["a.1","b.1"],({},{"a.":"c.","b.":"c."}))
        diff = reconcile(names,{"a":"b"},{"b":1,"c":1})
        self.assertEqual(diff["matched"],1)
        self.assertEqual(diff["missing"],["c"])
        self.assertEqual(diff["unexpected"],list(names.values()))

    def test_fail_capacity_before_staging(self):
        with TemporaryDirectory() as folder, patch("tools.check_gpu_inputs.prepare") as model, \
                patch("tools.check_gpu_inputs.local_plan",return_value={"fit":"unknown"}) as plan, \
                patch("builtins.print"):
            with self.assertRaisesRegex(ValueError,"insufficient"):
                stage(Path(folder)/"run")
            model.assert_not_called()
            self.assertEqual(plan.call_args.args[1].concurrency,4)
            self.assertGreater(plan.call_args.args[0]["max_bytes"],inputs.CATALOG[inputs.MODEL]["max_bytes"])
