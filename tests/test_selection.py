"""Check the source intervention, arm identities, panel isolation and no-loss rule."""
import json
from pathlib import Path
import unittest

from research import tool_order as t
from research.build_instruction import OLD, NEW, change
from tests.test_tool_order import fixture, calls


def pair(model="qwen35-2b",panel="control",tie=False):
    d=fixture()
    arm=dict(zip(t.ENGINES,t.ARMS))
    binaries=dict(zip(t.ARMS,["a"*64,"b"*64]))
    build=dict(upstream=t.MAGNITUDE,overlay=t.ORIGINAL_PATCH,original=t.BEFORE,modified=t.AFTER,
               binaries=binaries,rustc="rustc 1.91.1 (fixture)")
    cfg=dict(d[0]["configuration"],**t.settings(model),panel=panel)
    cfg.update(pair=build,binaries=binaries)
    d[0]=dict(configuration=cfg,id=t.identity(cfg))
    used=t.exclusions(model,panel)
    seeds=iter(range(5000))
    for record in d[1:-1]:
        if "seed" in record:
            for seed in seeds:
                jobs=t.requests(seed,model)
                ids={t.wire(j) for j in jobs}
                if t.in_panel(jobs,panel) and used.isdisjoint(ids):
                    used.update(ids)
                    record["seed"]=seed
                    break
            else:
                raise AssertionError("bad fixture seed selection")
            continue
        record["worker"]=arm[record["worker"]]
        for phase in record["phases"]:
            for job,r in zip(jobs,phase["rows"]):
                expected=job[2]
                if not tie and record["worker"]=="injected" and job[1]=="mandatory" and len(expected)==2:
                    expected=expected[:1]
                r.update(wire=t.wire(job),calls=calls(expected))
    return d


class Selection(unittest.TestCase):
    def test_grammar_profile_does_not_follow_alias_or_environment(self):
        import os
        from unittest.mock import patch
        from reflow.engine import launch
        from reflow.plan import Workload
        from reflow.models import CATALOG
        from research.build_instruction import control_overlay
        import tempfile
        self.assertEqual(control_overlay(),t.ORIGINAL_PATCH)
        switch="REFLOW_SINGLE_FUNCTION_GRAMMAR"
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{switch:"1"}), \
             patch("reflow.engine.executable",return_value=Path("mock-engine")):
            home=Path(root)
            key=home/"worker.key"
            key.write_text("0"*64)
            info=dict(CATALOG["qwen35-08b"],name="alias")
            self.assertEqual(info["sha256"],t.WEIGHTS)
            def active(model,w=Workload(),device="cpu",**options):
                return launch(home,model,w,device,key,9527,**options)[1].get(switch)
            self.assertEqual(active(info),"1")
            self.assertEqual(active(info,threads=2,tuning_seconds=2),"1")
            self.assertIsNone(active(dict(info,sha256="0"*64,name="qwen35-08b")))
            for device in ("cuda","metal"):
                self.assertIsNone(active(info,device=device))
            for w in (Workload(1024,1,16),Workload(4096,2),Workload(4096,1,128)):
                self.assertIsNone(active(info,w))
            for name in ("qwen35-2b","qwen35-4b"):
                self.assertIsNone(active(dict(CATALOG[name],name=name)))
            self.assertIsNone(active(dict(info,engine="llama")))


    def test_only_the_extra_sentence_is_gated(self):
        before=b"filter_names();\n"+OLD+b"select_grammar();\n"
        self.assertEqual(change(before),b"filter_names();\n"+NEW+b"select_grammar();\n")
        self.assertIn(b"if !request.parallel_tool_calls || names.len() != 1 || request.tools.len() != 1 {",NEW)
        for invalid in (b"missing",OLD*2):
            with self.assertRaises(ValueError):
                change(invalid)
        with self.assertRaises(ValueError):
            t.settings("qwen3-06b")

    def test_exclude_both_prior_draws_and_separate_panels(self):
        used=t.exclusions(t.MODEL,"a")
        self.assertEqual(len(used),210)
        for panel in ("a","b"):
            count=0
            for seed in range(1200):
                work=t.requests(seed)
                ids={t.wire(j) for j in work}
                if t.in_panel(work,panel) and used.isdisjoint(ids):
                    self.assertNotEqual(t.in_panel(work,"a"),t.in_panel(work,"b"))
                    used.update(ids)
                    count+=1
                    if count==6:
                        break
            self.assertEqual(count,6)
        for bad in ((None,"a"),("qwen35-2b","b"),(t.MODEL,"control")):
            with self.assertRaises(ValueError):
                t.exclusions(*bad)

    def test_reject_degraded_secondary_answers_or_mismatched_controls(self):
        d=pair()
        self.assertTrue(t.analyze(d)["qualifies_in_this_job"])
        rows=d[3]["phases"][0]["rows"]
        n=next(i for i,r in enumerate(rows) if len(r["calls"])==1)
        rows[n]["calls"]=[]
        self.assertFalse(t.analyze(d)["qualifies_in_this_job"])
        cfg=d[0]["configuration"]
        cfg["pair"]["modified"]="0"*64
        d[0]["id"]=t.identity(cfg)
        with self.assertRaises(ValueError):
            t.analyze(d)

    def test_ties_only_qualify_in_the_larger_controls(self):
        for model in t.FAMILIES[1:]:
            data=t.analyze(pair(model,tie=True))
            self.assertEqual(data["groups"]["repeat-mandatory-2"]["paired_95"],[0,0])
            self.assertTrue(data["qualifies_in_this_job"])
        self.assertFalse(t.analyze(pair(t.MODEL,"a",tie=True))["qualifies_in_this_job"])

    def test_disjoint_panels_and_negative_control(self):
        from research.selection import compare, PANELS
        logs=[pair(name,panel,panel=="control") for name,panel in PANELS]
        result=compare(logs)
        self.assertTrue(result["quality_criteria_met"])
        self.assertEqual(result["unique_bodies"],432)
        self.assertFalse(result["serving_gain"])
        with self.assertRaises(ValueError):
            compare([logs[0],logs[0],*logs[2:]])
        with self.assertRaises(ValueError):
            compare(logs[:-1])
        first=logs[0]
        jobs=t.requests(first[1]["seed"])
        pos=next(i for i,j in enumerate(jobs) if j[1]=="automatic")
        # Even a gain on the automatic negative control changes the result.
        first[2]["phases"][0]["rows"][pos]["calls"]=[]
        report=t.analyze(first)
        self.assertEqual(report["automatic_differences"],1)
        self.assertFalse(report["qualifies_in_this_job"])
        self.assertFalse(compare(logs)["quality_criteria_met"])

    def test_regrade_original_worker_selection(self):
        root=Path(__file__).resolve().parents[1]/"evidence/serving"
        for n,magnitude in ((1,156),(2,148)):
            path=root/f"tool-order-{n}.jsonl"
            log=list(map(json.loads,path.read_bytes().splitlines()))
            stats=t.analyze(log)
            self.assertEqual(stats,json.loads((root/f"tool-order-{n}-summary.json").read_bytes()))
            self.assertTrue(stats["complete"] and stats["qualifies_in_this_job"])
            self.assertEqual([stats["accounting"][k]["credit"] for k in t.ENGINES],[magnitude,216])
            for phase in t.PASSES:
                effect=stats["groups"][phase+"-mandatory-2"]
                self.assertEqual(effect["deltas"],[3]*6)
                self.assertEqual(effect["lost_correct"],0)

    def test_route_controls_preserve_the_wire_defaults(self):
        from research.build_instruction import route_fixture
        source=route_fixture("injected")
        self.assertEqual(source.replace(b"let original = true",b"let original = false"),
                         route_fixture("grammar"))
        self.assertNotIn(b"@@",source)
        records=json.loads(source.split(b'r###"')[1].split(b'"###')[0])
        self.assertEqual(len(records),9)
        for api in t.PATHS:
            cases={mode:x for protocol,mode,x in records if protocol==api}
            self.assertEqual(set(cases),{"serial","automatic","mandatory"})
            base=cases["mandatory"]
            self.assertEqual({k:v for k,v in base.items() if k!="tool_choice"},cases["automatic"])
            self.assertNotIn("parallel_tool_calls",base)
            if api=="messages":
                self.assertEqual(base["tool_choice"],dict(type="tool",name="lookup"))
                self.assertTrue(cases["serial"]["tool_choice"]["disable_parallel_tool_use"])
            else:
                self.assertEqual(base["tool_choice"],"required")
                self.assertFalse(cases["serial"]["parallel_tool_calls"])
