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

    def test_interim_x64_checks_bind_installer_and_interruption_bytes(self):
        import ast
        import re
        from research.platform_calls import WORKERS
        from reflow.models import CATALOG
        report=self.records("x64.json")
        self.assertEqual((report["run"],report["build"],report["release"]),(49261625340,49253353727,False))
        self.assertEqual(report["source"],"6662d7769740a26568c75bf516b1b272b7215a70")
        digests={"linux":"5b12eb4cde528da13115d317fb2daede1459bbc940790fd2fa0edc3e8f59e32f",
                 "win32":"e8da3f3105da08c776af5f14ef96424d8e7e43411612f94d89490e205f365909"}
        self.assertCountEqual([r["system"] for r in report["jobs"]],digests.keys())
        for job in report["jobs"]:
            sys,lines=job["system"],job["lines"]
            self.assertEqual(job["conclusion"],"success")
            self.assertEqual(job["sha256"],digests[sys])
            self.assertTrue(lines[-1].startswith("Verified Reflow-0.1.0-native-"))
            self.assertTrue(lines[-1].endswith(" "+digests[sys]))
            self.assertEqual(self.recount(dict(observations=lines)),(108,0,6))
            [hint]=[l.split() for l in lines if l.startswith("Installed hint ")]
            self.assertEqual(hint[2:],[sys,WORKERS.get(sys,"eaf95385f8f8edd141a0f5157cfd223534be36c18e905e510a4fcf0f6abcc10f"),
                                       str(sys=="win32")])
            refs=[]
            for n,line in enumerate(l for l in lines if l.startswith("Installed interruption ")):
                mark="decode" if n%2 else "prefill"
                found=re.fullmatch(r"Installed interruption %d %s (\{[^}]+\}) (\{[^}]+\})"%(n//2,mark),line)
                self.assertIsNotNone(found)
                where,follow=map(ast.literal_eval,found.groups())
                if n%2:
                    self.assertGreaterEqual(where["visible_chunks"],2)
                else:
                    self.assertTrue(0 < where["prefill"] < where["prompt"])
                refs.append(follow)
            self.assertEqual(refs,[dict(sha256="e2f6e357672e20a2feebe5311e37026e88fb7cfecf573a614c938651f323fd84",
                                        completion_tokens=10,prompt_tokens=221)]*6)
            [client]=[json.loads(l.removeprefix("DESKTOP_LIVE ")) for l in lines if l.startswith("DESKTOP_LIVE ")]
            self.assertEqual((client["platform"],client["weights"]),(sys,CATALOG["qwen3-06b"]["sha256"]))
            self.assertEqual([client[k] for k in ("mixed","cancelled","rejected","calibration_correct",
                            "calibration_attempts","stopped","profile_undone")],[12,3,0,0,3,True,True])
            self.assertEqual(client["calibration_outcomes"]["unexpected_text"],3)

    def test_both_visible_apple_client_studies_miss_the_unchanged_limit(self):
        from research.activity import STAGES
        for label,version in (("mac-timer-activity","15.8.3"),("mac-timer-activity26","26.7.3")):
            data=self.records(label+".json")
            self.assertEqual(data["header"]["os"],version)
            self.assertTrue(data["header"]["desktop"] and not data["header"]["gpu"])
            self.assertEqual(tuple((r["busy"],r["activity"]) for r in data["rows"]),STAGES)
            for row in data["rows"]:
                for key in ("event_ms","tk_ms"):
                    self.assertTrue(row[key]["n"]>0 and row[key]["p99"]>50)

    def test_second_release_rehearsal_retains_ubuntu_failure_despite_prior_pass(self):
        report=self.records("rehearsal-two.json")
        self.assertEqual(len(report),3)
        self.assertEqual({r["run"] for r in report},{49264419157})
        self.assertEqual({r["revision"] for r in report},{self.records("x64.json")["source"]})
        self.assertEqual({r["system"]:self.recount(r) for r in report},
                         {"windows-2025":(108,0,6),"macos-15":(108,0,6),"ubuntu-24.04":(45,3,6)})
        for row in report:
            lines=row["observations"]
            ok=row["system"]!="ubuntu-24.04"
            self.assertEqual(row["outcome"],"success" if ok else "failure")
            [hint]=[l for l in lines if l.startswith("Installed hint ")]
            self.assertEqual(hint.split()[-1],str(ok))
            ui=[json.loads(l.removeprefix("DESKTOP_LIVE ")) for l in lines if l.startswith("DESKTOP_LIVE ")]
            self.assertEqual(len(ui),int(ok))
            if ok:
                self.assertEqual((ui[0]["mixed"],ui[0]["cancelled"],ui[0]["calibration_correct"]),(12,3,0))
            else:
                self.assertIn("RuntimeError: installed interoperability failure",lines)
                previous=self.records("x64.json")
                [earlier]=[j["lines"] for j in previous["jobs"] if j["system"]=="linux"]
                self.assertIn(hint,earlier)

    def test_matched_preview_rehearsal(self):
        from pathlib import Path
        from tools.release import digest, receipt
        base=Path(__file__).resolve().parents[1]/"evidence/qualification"
        self.assertEqual(digest(base/"staged-checks.json"),
                         "15e29eb356f3579fe1b6bc0dce1e9ec0f749971b62d72648abfb8c3b3ec11150")
        self.assertEqual(digest(base/"staged-desktop.json"),
                         "74f8f57bf2eddd9ce698b194ad84be80b4f2fcf202b68e02be0d3232f68a77ac")
        data=self.records("staged-checks.json")
        ui=self.records("staged-desktop.json")
        self.assertEqual(ui["revision"],data["source"])
        self.assertEqual(ui["run"],data["verification_run"])
        self.assertEqual((data["source"],data["build"],data["verification_run"]),
                         ("bc6fa0f0e1e0f692557eb5bfb385b8acbed1b1cb",49462983634,49465714156))
        self.assertEqual({job["platform"] for job in ui["jobs"]},{"darwin","win32","linux"})
        self.assertEqual(set(data["installers"]),{job["asset"] for job in ui["jobs"]})
        self.assertEqual({job["job"] for job in ui["jobs"]},{152274116676,152274116700,152274116711})
        for j in ui["jobs"]:
            package=data["installers"][j["asset"]]
            self.assertEqual(j["digest"],package["sha256"])
            checks=package["checks"]
            receipt(data["source"],data["build"],j["asset"],j["digest"],ui["run"],checks)
            self.assertEqual(j["worker"],checks["qwen3-06b/llama"]["worker"])
            self.assertEqual(j["weights"],checks["qwen3-06b/llama"]["weights"])
            self.assertEqual(sum(outcome=="pass" for record in checks.values()
                                 for r in record["rounds"] for outcome in r.values()),108)
            self.assertEqual((j["mixed"],j["cancelled"],j["rejected"]),(12,3,0))
            self.assertTrue(j["profile_undone"] and j["stopped"])
            self.assertEqual(j["calibration_outcomes"]["unexpected_text"],3)
            self.assertEqual((j["calibration_correct"],j["structured"]["correct"]),(0,3))
