import json
import unittest

from reflow.conformance import check
from reflow.server import validate
from research import package_calls as study
from tests.test_gateway import stream_fixture


class InstalledCallBodies(unittest.TestCase):
    def test_probes_replay_the_original_and_only_change_specified_fields(self):
        for api in study.PATHS:
            actual=[]
            def capture(body):
                actual.append(body)
                return iter(stream_fixture(api,True))
            check(capture,api,study.MODEL,"tools")
            self.assertEqual(len(actual),1)
            salts=set()
            for phase in ("before","after"):
                for variant in study.VARIANTS:
                    body=study.body(api,variant,phase)
                    validate(json.dumps(body).encode(),study.MODEL,responses=api=="responses")
                    if variant!="original":
                        salts.add(body.pop("cache_salt"))
                    if variant in study.INSTRUCTIONS:
                        if api=="chat":
                            instruction=body["messages"].pop(0)["content"]
                        else:
                            instruction=body.pop("instructions" if api=="responses" else "system")
                        self.assertEqual(instruction,study.INSTRUCTIONS[variant])
                    self.assertEqual(body,actual[0])
            self.assertEqual(len(salts),6)


class InstallerFindings(unittest.TestCase):
    def records(self,name):
        from pathlib import Path
        return json.loads((Path(__file__).resolve().parents[1]/"evidence"/"qualification"/name).read_bytes())

    def recount(self,job):
        import ast
        passed=failed=interruptions=0
        keys={(wire,kind) for wire in study.PATHS for kind in ("text","schema","tools","cancel")}
        tasks=set()
        for line in job["observations"]:
            if line.startswith("Installed worker "):
                _,_,system,name,engine,_=line.split()
            elif line.startswith("Installed interruption "):
                self.assertEqual(engine,"magnitude")
                interruptions+=1
            elif line.startswith("Mixed suite "):
                self.assertFalse(tasks)
            elif line.startswith("Installed pass "):
                _,_,model,wire,kind=line.split()
                self.assertEqual(model,name)
                self.assertNotIn((wire,kind),tasks)
                tasks.add((wire,kind))
                passed+=1
            elif line.startswith("Installed outcomes "):
                _,_,host,model,binary,raw=line.split(maxsplit=5)
                self.assertEqual((host,model),(system,name))
                self.assertRegex(binary,"^[a-f0-9]{64}$")
                for wire,kind,issue,why in ast.literal_eval(raw):
                    self.assertEqual((name,engine,kind,issue,why),
                                     (study.MODEL,"magnitude","tools","ValueError","second lookup missing"))
                    self.assertNotIn((wire,kind),tasks)
                    tasks.add((wire,kind))
                    failed+=1
                self.assertEqual(tasks,keys)
                tasks.clear()
        self.assertFalse(tasks)
        return passed,failed,interruptions

    def test_refused_launches_and_first_failed_full_matrix(self):
        jobs=self.records("mac-startup.json")
        self.assertEqual([x["run"] for x in jobs],[49228506053,49230133096,49231193729])
        self.assertEqual([self.recount(x) for x in jobs],[(36,0,0),(36,0,0),(45,3,6)])
        self.assertEqual([x["outcome"] for x in jobs],["failure"]*3)
        waits=[x.split() for x in jobs[1]["observations"] if x.startswith("Mac handoff ")]
        self.assertEqual(len(waits),60)
        self.assertTrue(all(int(x[5])<int(x[7])==3552416000 for x in waits))
        report=self.records("rehearsal.json")
        self.assertEqual(report["build"]["build"],study.BUILD)
        installed=report["installs"]
        self.assertEqual({d["run"] for d in installed},{49232036397})
        self.assertEqual({d["revision"] for d in installed},{report["build"]["sha"]})
        self.assertEqual({d["system"]:self.recount(d) for d in installed},
                         {"ubuntu-24.04":(108,0,6),"macos-15":(45,3,6),"windows-2025":(45,3,6)})
        self.assertEqual(sum(d["outcome"]=="failure" for d in installed),2)
        for suffix,sha in study.FILES.values():
            self.assertTrue(any(sha+"  Reflow-0.1.0-native-"+suffix in row["suite"]
                                for row in report["build"]["results"]))

    def test_fixed_question_before_and_after_in_fresh_and_shared_partitions(self):
        from research.tool_order import exact,wire
        from research.platform_calls import WORKERS
        results=self.records("probes.json")
        self.assertEqual(len(results),3)
        self.assertEqual({r["run"] for r in results},{49233019588})
        seen=set()
        for job in results:
            data=job["probes"]
            self.assertEqual(len(data),26)
            host=data[0]["system"]
            self.assertNotIn(host,seen)
            seen.add(host)
            if host!="linux":
                self.assertEqual(data[0]["worker"],WORKERS[host])
            self.assertEqual(job["outcome"],"success" if host=="linux" else "failure")
            i=0
            for phase in ("before","after"):
                meta=data[i]
                i+=1
                self.assertEqual((meta["system"],meta["phase"],meta["model"],meta["worker"],meta["build"]),
                                 (host,phase,study.WEIGHTS,data[0]["worker"],study.BUILD))
                for variant in study.VARIANTS:
                    for api in study.PATHS:
                        row=data[i]
                        i+=1
                        self.assertEqual((row["api"],row["phase"],row["variant"],row["status"],row["http_status"]),
                                         (api,phase,variant,"complete",200))
                        self.assertEqual(row["wire"],wire((api,"mandatory",[4,7],study.body(api,variant,phase))))
                        correct=host=="linux" or variant in ("order","repeat")
                        self.assertTrue(exact(row["calls"],[4,7] if correct else [4]))
                        self.assertEqual(row["ordered"],correct)
        self.assertEqual(seen,{"win32","darwin","linux"})
