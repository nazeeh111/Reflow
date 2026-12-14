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
