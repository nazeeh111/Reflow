"""Recount all mixed checks from the recorded three-platform installer run."""
import ast
import json
from pathlib import Path
import unittest

from reflow.models import CATALOG


class InstalledChecks(unittest.TestCase):
    def test_three_rounds_per_worker_with_content_failures(self):
        data = json.loads((Path(__file__).resolve().parents[1]/"evidence/installed.json").read_bytes())
        self.assertEqual((data["build"],data["run"]), (48989446377,48989646753))
        self.assertEqual(data["revision"],"1eaaeb836b39bc4dee5bcfbf57f0a21362d2ae5b")
        expected = {(api, kind) for api in ("chat","messages","responses")
                    for kind in ("text","schema","tools","cancel")}
        systems = set()
        for job in data["jobs"]:
            outcomes, receipts, windows = {}, [], []
            for line in job["lines"]:
                if line.startswith("Installed plan "):
                    _,_,platform,name,_,weights = line.split()
                    self.assertEqual(weights, CATALOG[name]["sha256"])
                elif line.startswith("Installed worker "):
                    _,_,system,model,engine,_ = line.split()
                    self.assertEqual((system,model), (platform,name))
                    self.assertNotIn((model,engine), outcomes)
                    outcomes[model,engine] = []
                elif line.startswith("Mixed suite "):
                    _,_,host,model_name,trial = line.split()
                    self.assertEqual((host,model_name),(platform,name))
                    self.assertEqual(int(trial),len(outcomes[model,engine])+1)
                    passed = []
                elif line.startswith("Installed pass "):
                    _,_,model_name,api,kind = line.split()
                    self.assertEqual(model_name,model)
                    passed.append((api,kind))
                elif line.startswith("Installed outcomes "):
                    _,_,host,model_name,worker,faults = line.split(maxsplit=5)
                    self.assertEqual((host,model_name),(platform,name))
                    self.assertRegex(worker,r"^[a-f0-9]{64}$")
                    errors = ast.literal_eval(faults)
                    missing = [(api,kind) for api,kind,_,_ in errors]
                    self.assertCountEqual(passed + missing,expected)
                    known = [(api,"tools","ValueError","second lookup missing")
                             for api in ("chat","messages","responses")]
                    self.assertCountEqual(errors, known if engine == "magnitude" else [])
                    outcomes[model,engine].append(worker)
                elif line.startswith("Verified Reflow-"):
                    self.assertRegex(line,r"^Verified Reflow-[\w.-]+ [a-f0-9]{64}$")
                    receipts.append(line)
                elif " checked " in line:
                    windows.append(line)
            self.assertEqual((len(receipts),len(windows)), (1,3))
            self.assertEqual(set(outcomes),{("qwen3-06b","llama"), ("qwen35-08b","magnitude"),
                                            ("qwen35-08b","llama")})
            for runs in outcomes.values():
                self.assertEqual((len(runs),len(set(runs))), (3,1))
            self.assertNotIn(platform,systems)
            systems.add(platform)
        self.assertEqual(systems,{"darwin","linux","win32"})

    def test_rehearsal_keeps_unqualified_mac_separate(self):
        import hashlib
        from tools.release import receipt
        raw = (Path(__file__).resolve().parents[1]/"evidence/installer-rehearsal.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "9869b9fe5dc643c5a29767b14adacc1fbe3ef57be58301443d234e1d036015ce")
        report = json.loads(raw)
        self.assertEqual((report["build"],report["verification_run"]), (49013180141,49013357890))
        checks = []
        for asset, result in report["installers"].items():
            receipt(report["source"],report["build"],asset,result["sha256"],
                    report["verification_run"],result["checks"],historical=True)
            for worker,v in result["checks"].items():
                if asset.endswith("macos.pkg") and worker=="qwen35-08b/magnitude":
                    self.assertEqual(v,"unqualified for capacity")
                else:
                    checks.extend(t for r in v["rounds"] for t in r.values())
        self.assertEqual((checks.count("pass"), checks.count("second lookup missing"), len(checks)),
                         (270,18,288))

    def test_candidate_installed_workload_both_workers_per_platform(self):
        import hashlib
        from tools.release import receipt
        raw = (Path(__file__).resolve().parents[1]/"evidence/installer-candidate.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "c2adcd9af1c3c1b0a5247cda985fbfb8d4acb1f17f74b24843d30ae0558fc56a")
        report=json.loads(raw)
        self.assertEqual((report["build"],report["verification_run"]),(49014697507,49014848186))
        self.assertEqual(len(report["installers"]),3)
        for name,item in report["installers"].items():
            receipt(report["source"],report["build"],name,item["sha256"],
                    report["verification_run"],item["checks"],historical=True)
            rows=item["checks"]
            self.assertEqual(rows["qwen35-08b/llama"]["weights"],rows["qwen35-08b/magnitude"]["weights"])
            self.assertEqual(rows["qwen35-08b/llama"]["context"],rows["qwen35-08b/magnitude"]["context"])
            for worker,record in rows.items():
                outcomes=[value for wave in record["rounds"] for value in wave.values()]
                self.assertEqual(outcomes.count("pass"),27 if worker.endswith("magnitude") else 36)
