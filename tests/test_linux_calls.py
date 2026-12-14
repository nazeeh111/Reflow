import json
import unittest

from reflow.guidance import repeat_turn
from reflow.protocols import PATHS
from reflow.server import validate
from research import linux_calls as study


class LinuxCases(unittest.TestCase):
    def test_identical_transform_and_fresh_prompts(self):
        used=set()
        for panel in "ab":
            jobs=list(study.jobs(971,panel))
            self.assertEqual(len(jobs),312)
            for i in range(0,len(jobs),2):
                task=jobs[i][0]
                key=task["function"],tuple(task["expected"])
                self.assertNotIn(key,study.exclusions())
                self.assertNotIn((task["api"],key),used)
                used.add((task["api"],key))
                pair=jobs[i:i+2]
                old,new=({c["variant"]:b for c,b in pair}[name] for name in study.repeat.POLICIES)
                for t,b in pair:
                    self.assertEqual(t["request_id"],study.identity(b))
                    validate(json.dumps(b).encode(),study.repeat.pilot.MODEL,responses=t["api"]=="responses")
                self.assertLessEqual(len(json.dumps(old).encode()),1024)
                for side in (old,new):
                    self.assertEqual("cache_salt" in side,task["round"]<12)
                    side.pop("cache_salt",None)
                self.assertEqual(repeat_turn(PATHS[task["api"]],old),new)
        self.assertEqual(len(used),312)

    def test_diagnostic_uses_failed_ubuntu_package(self):
        self.assertEqual(study.SPEC["build"],49253353727)
        x64=study.strict_json((study.repeat.ROOT/"qualification/x64.json").read_bytes())
        [original]=[j for j in x64["jobs"] if j["system"]=="linux"]
        self.assertEqual(study.SPEC["installer"],original["sha256"])
        self.assertIn("Installed hint linux "+study.WORKERS["linux"]+" False",original["lines"])

    def test_both_installed_panels_and_failed_qualification(self):
        from tests.test_package_calls import InstallerFindings
        root=study.repeat.ROOT
        checks=study.strict_json((root/"qualification/linux-calls.json").read_bytes())
        self.assertEqual((checks["run"],checks["draw"]),(49267666907,151577523706))
        tests=[]
        for j in checks["jobs"]:
            self.assertEqual(InstallerFindings().recount(j),(36,0,6))
            path=root/"serving"/("repeat-linux-"+j["panel"])
            rows=list(map(study.strict_json,path.with_suffix(".jsonl").read_bytes().splitlines()))
            self.assertEqual(rows[1]["seed"],int(checks["seed"]))
            self.assertEqual(rows[0]["configuration"]["revision"],checks["revision"])
            tests.append(rows)
            report=study.grade(rows)
            self.assertEqual(report,study.strict_json(path.with_name(path.name+"-summary.json").read_bytes()))
            self.assertTrue(report["eligible"])
            primary=report["groups"]["2"]
            self.assertEqual(primary["correct_97_5_exact"][0],0)
            self.assertEqual(primary["arms"]["repeat"]["correct"],72)
            self.assertEqual(primary["arms"]["isolated"]["correct"],72 if j["panel"]=="a" else 69)
        self.assertEqual(study.compare(tests),dict(credited=False,compatibility=False,serving_gain=False))

    def test_plan_warns_about_later_omissions(self):
        from reflow.cli import describe
        from reflow.plan import Workload
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            result=describe(Path(tmp),"qwen35-08b",Workload(4096),"cpu",ram=16<<30)
        info=result["tool_observation"]
        self.assertEqual(info["first_pass"],[18,18])
        self.assertIn("missed a second call",info["summary"])
        self.assertEqual(info["linux_checks"],"docs/linux-calls.md")
