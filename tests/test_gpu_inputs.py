"""No network access or weights required for these failure cases."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reflow.models import _gguf_directory, digest, inspect_gguf
from research import gpu_inputs as inputs
from tests.test_store import fixture
from tools.check_gpu_inputs import reconcile, stage, verify_layout, VISION_PROJECTION
from research.measure import identity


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

    def test_only_exact_draft_and_temporal_split_explain_name_differences(self):
        draft = sorted("mtp."+str(i) for i in range(15))
        text = {"a":"text"}
        vision = {"v":VISION_PROJECTION,"v2":VISION_PROJECTION+".1"}
        index = [*draft,"text",VISION_PROJECTION]
        with patch("tools.check_gpu_inputs.MTP_NAMES",identity(draft)):
            layout = verify_layout(reconcile(text,vision,index),vision,index)
            self.assertEqual(layout["draft_omitted"],15)
            for changed,t,v in ((index+["missing"],text,vision),
                                (index[1:]+["mtp.other"],text,vision),
                                (index,{"a":"text","b":"extra"},vision),
                                (index,text,{"v":VISION_PROJECTION}),
                                (index,text,{"v2":VISION_PROJECTION+".1"})):
                with self.assertRaises(ValueError):
                    verify_layout(reconcile(t,v,changed),v,changed)

    def test_both_observed_mappings_and_first_failure_are_preserved(self):
        from reflow.client import strict_json
        from tools.check_gpu_inputs import INDEX_SHA, MTP_NAMES
        path=Path(__file__).resolve().parents[1]/"evidence"/"loader.json"
        first,last=strict_json(path.read_bytes())
        self.assertEqual((first["outcome"],last["outcome"]),("failure","success"))
        self.assertNotEqual(first["job"],last["job"])
        self.assertIsNone(first["layout"])
        self.assertEqual(last["layout"],dict(projection_slices=2,draft_omitted=15,draft_names=MTP_NAMES))
        self.assertEqual(first["mapping"],last["mapping"])
        self.assertEqual(last["mapping"],dict(**inputs.expected_pins(),gpu_measured=False,index_sha256=INDEX_SHA,
                         matched=473,missing=15,qwen_revision=inputs.QWEN,source_names=488,unexpected=1,
                         tokenizer=inputs.TOKENIZER_SHA,weights=inputs.CATALOG[inputs.MODEL]["sha256"]))
        for outcome in (first,last):
            self.assertEqual(outcome["download"]["verified"],outcome["mapping"]["weights"])
            self.assertEqual(outcome["download"]["requests"],[["bytes=65536-",206]])
