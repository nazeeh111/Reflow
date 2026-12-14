"""Test offline workload advice against exact recorded artifacts."""
import io
import json
from pathlib import Path
import os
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

    def test_worker_advice_keeps_failed_diagnoses(self):
        root=Path(__file__).resolve().parents[1]
        for spec in CATALOG.values():
            info=observation(spec["sha256"])
            if spec["sha256"]!=CATALOG["qwen35-4b"]["sha256"]:
                self.assertNotIn("code_diagnosis",info)
                continue
            actual=[]
            for i in (1,2):
                path=root/f"evidence/serving/code-{i}.jsonl"
                data=list(map(json.loads,path.read_bytes().splitlines()))
                self.assertEqual(data[0]["configuration"]["weights"],spec["sha256"])
                actual.extend(r["correct"] for arm in data if arm.get("run")=="reflow" for r in arm["rows"])
            result=info["code_diagnosis"]
            self.assertIn("Stock versus Reflow",result["scope"])
            self.assertIn("worker comparison",info["summary"])
            self.assertEqual((result["correct"],result["offers"]),(sum(actual),len(actual)))
            self.assertIn(f"{sum(actual)}/{len(actual)}",info["summary"])
            self.assertTrue((root/result["source"]).is_file())

    @patch.dict(os.environ, {"REFLOW_BIN":""})
    def test_candidate_requires_observed_engine_and_matching_workload(self):
        from reflow.cli import describe
        from reflow.guidance import compare, OBSERVED_WORKER
        from reflow.plan import Workload
        w=Workload(32768)
        with tempfile.TemporaryDirectory() as d:
            def plan(**opts):
                return describe(Path(d),"qwen35-4b",w,"cpu",ram=16<<30,**opts)
            def candidate(row):
                return compare([row],w,"cpu")["codex_candidate"]
            original=plan()
            recorded=original["agent_observation"]
            self.assertEqual(candidate(original),"qwen35-4b")
            self.assertEqual(recorded["observed_worker_sha256"],OBSERVED_WORKER)
            root=Path(__file__).resolve().parents[1]/"evidence/serving"
            cfg=json.loads((root/"code-1.jsonl").read_bytes().splitlines()[0])["configuration"]
            self.assertEqual(cfg["binaries"]["reflow"],OBSERVED_WORKER)
            self.assertIsNone(candidate(dict(original,worker_sha256=cfg["binaries"]["stock"])))
            self.assertIsNone(candidate(dict(original,device="metal")))
            self.assertIsNone(candidate(dict(original,engine="llama")))
            self.assertIsNone(candidate(dict(original,workload=dict(original["workload"],context=1024))))
            self.assertIsNone(candidate(plan(portable=True)))
            self.assertIsNone(candidate(plan(bin_dir=Path(d))))
            with patch.dict(os.environ,{"REFLOW_BIN":d}):
                self.assertIsNone(candidate(plan()))
                self.assertIsNone(plan()["agent_observation"])

    @patch.dict(os.environ, {"REFLOW_BIN":""})
    @patch("reflow.cli.executable",side_effect=FileNotFoundError)
    def test_exclude_unknown_different_or_oversized(self,_missing):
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

    @patch.dict(os.environ, {"REFLOW_BIN":""})
    def test_compare_verifies_present_executable_even_without_local_calibration(self):
        from reflow.guidance import OBSERVED_WORKER
        from reflow.models import digest
        with tempfile.TemporaryDirectory() as d:
            worker=Path(d)/"alternate"
            worker.write_bytes(b"Only inspect my identity")
            args=parser().parse_args(["--home",d,"compare","--ram-mib","16384"])
            def check(status,suggestion):
                with patch("sys.stdout",io.StringIO()) as output:
                    dispatch(args)
                    data=json.loads(output.getvalue())
                self.assertEqual(data["worker_check"],status)
                self.assertEqual(data["codex_candidate"],suggestion)
                row=next(r for r in data["models"] if r["name"]=="qwen35-4b")
                self.assertEqual(row["fit"],"likely")
                self.assertEqual(row["agent_observation"]["observed_worker_sha256"],OBSERVED_WORKER)
                return row["worker_sha256"]
            with patch("reflow.cli.executable",return_value=worker):
                self.assertEqual(check("different",None),digest(worker))
                with patch("reflow.cli.digest",return_value=OBSERVED_WORKER):
                    self.assertEqual(check("matched","qwen35-4b"),OBSERVED_WORKER)
                with patch("reflow.cli.digest",side_effect=OSError):
                    self.assertIsNone(check("unreadable",None))
            with patch("reflow.cli.executable",side_effect=FileNotFoundError):
                self.assertIsNone(check("not-installed","qwen35-4b"))
            with patch("reflow.cli.executable",side_effect=PermissionError):
                self.assertIsNone(check("unreadable",None))
            self.assertFalse(list(Path(d).rglob("*.gguf")))

    def test_mac_requires_full_tool_profile_and_measured_headroom(self):
        from tools.installed import workload_options
        from reflow.plan import estimate, Workload
        calls = []
        free = 4_000_000_000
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
            self.assertIn("4096",options)
            self.assertEqual(p["workload"]["prefill"],256)
            self.assertEqual(p["workload"]["reserve"],384*1024*1024)
            self.assertEqual(len(calls),1)
            self.assertEqual(options,workload_options(launch,"qwen35-08b","darwin",portable=True)[1])
            self.assertEqual(len(calls),2)
            free = p["ram_needed"] + p["workload"]["reserve"] - 1
            with self.assertRaises(RuntimeError):
                workload_options(launch,"qwen35-08b","darwin")
            self.assertEqual(len(calls),3)

    def test_handoff_rechecks_the_stored_model_and_profile(self):
        from tools.installed import verify_profile
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            profile=root/"codex"/"config.toml"
            calls=[]
            def launch(*args):
                calls.append(args[0])
                if args[0]=="list":
                    return json.dumps([{"name":"local","sha256":"a"*64}])
                if args[0]=="connect":
                    profile.parent.mkdir()
                    profile.write_text("temporary")
                if args[0]=="disconnect":
                    profile.unlink()
            with self.assertRaisesRegex(RuntimeError,"mismatch"):
                verify_profile(launch,root,"local",11,"b"*64)
            self.assertEqual(calls,["list"])
            self.assertEqual(verify_profile(launch,root,"local",11,"a"*64),"a"*64)
            self.assertEqual(calls,["list","list","connect","disconnect"])
            self.assertFalse(profile.exists())

    def test_stale_worker_log_cannot_explain_a_new_refusal(self):
        from tools.installed import startup_reason,log_identity
        from reflow.models import atomic_write
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            path=p/"startup-worker.log"
            path.write_text("old portable worker")
            old=log_identity(p)
            self.assertEqual(startup_reason(p,old),[])
            atomic_write(path,b"new process")
            self.assertEqual(startup_reason(p,old),["new process"])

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

    def test_two_call_evidence_is_a_separate_worker_observation(self):
        from reflow.cli import describe
        from reflow.plan import Workload
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"REFLOW_BIN":""}):
            def plan(work=Workload(),model="qwen35-08b",device="cpu",**opts):
                return describe(Path(folder),model,work,device,ram=8<<30,**opts)
            for portable in (True,False):
                p=plan(portable=portable)
                group=p["tool_observation"]
                self.assertEqual(group["engine"],p["engine"])
                self.assertIn("Linux",group["summary"])
                if not portable:
                    self.assertIn("Mac and Windows",group["summary"])
                    self.assertTrue((root/group["platform_checks"]).is_file())
                self.assertEqual((group["requests_per_job"],group["distinct_prompts"]),(18,11 if portable else 12))
                for i,score in enumerate(group["first_pass"],1):
                    if portable:
                        data=json.loads((root/f"evidence/serving/tool-order-{i}-summary.json").read_bytes())
                        key="llama"
                    else:
                        results=json.loads((root/"evidence/serving/selection-summary.json").read_bytes())
                        self.assertTrue(results["quality_criteria_met"])
                        data=results["panels"]["qwen35-08b/"+("a" if i==1 else "b")]["statistics"]
                        key="grammar"
                    self.assertEqual(sum(data["groups"]["first-mandatory-2"][key].values()),score)
                if portable:
                    self.assertIsNone(p["agent_observation"])
                self.assertIsNone(p["speed_prediction"])
                self.assertTrue((root/group["source"]).is_file())
            for other in (plan(Workload(1024)),plan(Workload(4096,2)),plan(Workload(4096,1,128)),
                          plan(model="qwen35-4b"),plan(device="cuda"),plan(threads=2),
                          plan(tuning_seconds=3),plan(queue_order="deadline")):
                self.assertIsNone(other["tool_observation"])


    @patch.dict(os.environ, {"REFLOW_BIN":""})
    def test_linux_tool_settings_follow_the_verified_binary_before_fetch(self):
        from reflow.cli import describe
        from reflow.guidance import LINUX_WORKER
        from reflow.plan import Workload
        with tempfile.TemporaryDirectory() as folder, patch("reflow.cli.sys.platform","linux"):
            def plan(work=Workload(),device="cpu",**opts):
                return describe(Path(folder),"qwen35-08b",work,device,ram=8<<30,**opts)
            with patch("reflow.cli.executable",return_value=Path(folder)/"worker"):
                with patch("reflow.cli.digest",return_value=LINUX_WORKER):
                    first=plan()
                    active=plan(tuning_seconds=2)
                    self.assertEqual(first["tool_settings"],dict(tool_hint="separate",
                                     tuning_seconds=2,worker_sha256=LINUX_WORKER))
                    self.assertEqual(first["tool_settings"],active["tool_settings"])
                    self.assertIsNone(first["tuning_seconds"])
                    self.assertIn("360/360",active["tool_observation"]["summary"])
                    self.assertNotEqual(first["tool_observation"],active["tool_observation"])
                    for key in ("fit","sha256","ram_needed","estimated_slot_limit","agent_observation"):
                        self.assertEqual(first[key],active[key])
                    self.assertIsNone(active["speed_prediction"])
                    for wrong in (plan(Workload(4096,2)),plan(threads=2),plan(tuning_seconds=3),
                                  plan(portable=True),plan(bin_dir=Path(folder)),plan(device="cuda"),
                                  plan(queue=9),plan(queue_order="deadline")):
                        self.assertNotIn("tool_settings",wrong)
                for digest in ("f"*64,None):
                    with patch("reflow.cli.digest",return_value=digest,side_effect=OSError if digest is None else None):
                        other=plan(tuning_seconds=2)
                        self.assertNotIn("tool_settings",other)
                        self.assertIsNone(other["tool_observation"])
            self.assertFalse(list(Path(folder).rglob("*.gguf")))


class WorkerPresence(unittest.TestCase):
    @patch.dict(os.environ, {"REFLOW_BIN":""})
    def test_bad_executable_cannot_be_treated_as_an_uninstalled_worker(self):
        import reflow.engine as engine
        with tempfile.TemporaryDirectory() as d, patch.object(engine,"__file__",str(Path(d)/"engine.py")):
            root=Path(d)
            args=parser().parse_args(["--home",str(root/"trial"),"compare","--ram-mib","16384"])
            def check():
                with patch("sys.stdout",io.StringIO()) as output:
                    dispatch(args)
                    advice=json.loads(output.getvalue())
                self.assertIsNone(advice["codex_candidate"])
                self.assertEqual(advice["worker_check"],"unreadable")
            target=root/"bin"/("reflow-engine.exe" if os.name=="nt" else "reflow-engine")
            target.mkdir(parents=True)
            check()
            if os.name!="nt":
                target.rename(target.with_name("directory"))
                target.symlink_to("no-such-file")
                check()
