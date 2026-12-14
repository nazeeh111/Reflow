from pathlib import Path
import tempfile
import unittest

import json
from reflow.models import CATALOG
from tools.installed import results_of_round
from tools.release import WORKERS, PROBES, receipt, verify_tag, NAMES, assemble, digest, verify_run, validate_release, TAG


def records(filename="linux-amd64.deb"):
    from reflow.guidance import LINUX_WORKER, REPEAT_WORKERS
    data = {key:dict(weights=CATALOG[key.split("/")[0]]["sha256"],worker="e"*64,context=4096,
                     prefill=256,concurrency=1,rounds=[dict.fromkeys(PROBES,"pass") for i in range(3)])
            for key in WORKERS}
    system="win32" if filename.endswith("windows.zip") else "darwin" if filename.endswith("macos.pkg") else "linux"
    data["qwen35-08b/magnitude"].update(worker=REPEAT_WORKERS.get(system, LINUX_WORKER), repeat_hint=True,
                                         tool_hint="separate" if system=="linux" else "repeat")
    ref = dict(sha256="d"*64,completion_tokens=4,prompt_tokens=25)
    data["qwen35-08b/magnitude"]["integrity"] = dict(reference=ref,rows=[
        dict(phase=phase,cancellations=1,result=dict(ref),
             observed=dict(prefill=256,prompt=800) if phase=="prefill" else dict(visible_chunks=2))
        for phase in ("prefill","decode")*3])
    return data


class Release(unittest.TestCase):
    def test_each_worker_check_is_present_and_tied_to_the_release_run(self):
        linux = f"Reflow-{TAG[1:]}-native-linux-amd64.deb"
        mac = f"Reflow-{TAG[1:]}-native-macos.pkg"
        def check(data, filename=linux):
            return receipt("b"*40,17,filename,"5"*64,45,data)
        data = records()
        native, portable = "qwen35-08b/magnitude","qwen35-08b/llama"
        data[native]["rounds"][0]["chat.tools"] = "second lookup missing"
        for file in (linux,mac):
            with self.assertRaises(ValueError):
                check(data,file)
        data[native].update(context=1024,prefill=16)
        for file in (linux,mac):
            with self.assertRaises(ValueError):
                check(data,file)
        for worker in (native,portable):
            data = records()
            data[worker].update(context=1024,prefill=16)
            with self.assertRaises(ValueError):
                check(data,mac)
        data = records()
        data[native] = "unqualified for capacity"
        for file in (linux,mac):
            with self.assertRaises(ValueError):
                check(data,file)
        for change in (lambda d: d.pop(native), lambda d: d[portable]["rounds"].pop(),
                       lambda d: d[native]["rounds"][0].pop("messages.cancel"),
                       lambda d: d[native].update(weights="a"*64), lambda d: d[native].update(context=128),
                       lambda d: d[portable]["rounds"][0].update({"chat.tools":"second lookup missing"}),
                       lambda d: d[native]["rounds"][1].update({"chat.text":"second lookup missing"}),
                       lambda d: d[native].update(unexpected="not a field")):
            trial = records()
            change(trial)
            with self.assertRaises(ValueError):
                check(trial)

    def test_all_installed_worker_profiles_match_their_os(self):
        for ending in NAMES.values():
            filename=f"Reflow-{TAG[1:]}-native-{ending}"
            def verify(data):
                return receipt("b"*40,17,filename,"5"*64,45,data)
            verify(records(filename))
            for error in ("absent","changed","unknown","invalid","portable","missing_variant","wrong_variant"):
                data=records(filename)
                native=data["qwen35-08b/magnitude"]
                if error=="absent":
                    del native["repeat_hint"]
                elif error=="changed":
                    native["repeat_hint"]=not native["repeat_hint"]
                elif error=="unknown":
                    native["worker"]=("a"*64 if native["repeat_hint"] else
                        records("windows.zip")["qwen35-08b/magnitude"]["worker"])
                elif error=="invalid":
                    native["repeat_hint"]=int(native["repeat_hint"])
                elif error=="missing_variant":
                    del native["tool_hint"]
                elif error=="wrong_variant":
                    native["tool_hint"]="repeat" if native["tool_hint"]=="separate" else "separate"
                elif error=="portable":
                    data["qwen3-06b/llama"]["worker"]="9"*64
                with self.assertRaises(ValueError,msg=error):
                    verify(data)

    def test_installed_interruption_requires_observed_boundary_and_exact_follow_up(self):
        from unittest.mock import patch
        from tools.installed import interruption_checks
        from tools.release import verify_integrity
        valid=records()["qwen35-08b/magnitude"]["integrity"]
        counters=[dict(counters=dict(cancelled=n)) for i in range(6) for n in (i,i+1)]
        with patch("tools.installed.status_at",side_effect=counters), \
             patch("tools.installed.check_completion",return_value=valid["reference"]) as complete, \
             patch("tools.installed.interrupt",side_effect=[r["observed"] for r in valid["rows"]]) as stop:
            actual=interruption_checks(1234,"fake","qwen35-08b")
        self.assertEqual(actual,valid)
        salts=[c.args[2]["cache_salt"] for c in complete.call_args_list]
        self.assertEqual(len(set(salts)),7)
        self.assertEqual(salts[1:],[c.args[2]["cache_salt"] for c in stop.call_args_list])
        verify_integrity(actual)
        for edit in (lambda rows: rows.pop(),lambda rows: rows[0].update(cancellations=0),
                     lambda rows: rows[1]["observed"].update(visible_chunks=1),
                     lambda rows: rows[2]["observed"].update(prefill=800),
                     lambda rows: rows[5]["result"].update(sha256="f"*64)):
            test=records()["qwen35-08b/magnitude"]["integrity"]
            edit(test["rows"])
            with self.assertRaises(ValueError):
                verify_integrity(test)

    def test_no_logging_model_output_or_ambiguous_interrupts(self):
        row = dict(wire="chat",check="cancel",passed=True,observed_cancellations=1,private="omit")
        missed = dict(wire="responses",check="tools",passed=False,failure="ValueError",
                      reason="second lookup missing")
        self.assertEqual(results_of_round([row,missed]),
                         {"chat.cancel":"pass","responses.tools":"second lookup missing"})
        for invalid in ([row,row],[dict(row,observed_cancellations=0)],[dict(missed,reason="unknown")]):
            with self.assertRaises(RuntimeError):
                results_of_round(invalid)


    def test_build_and_remote_checks(self):
        sha = "a" * 40
        repository = "user/repo"
        run = dict(head_sha=sha, head_branch="main", event="workflow_dispatch", conclusion="success",
                   status="completed", head_repository={"full_name":repository}, path=".github/workflows/native.yml")
        verify_run(run, repository, sha)
        for change in (dict(head_branch="other"),dict(event="pull_request"),dict(head_sha="b"*40),
                       dict(conclusion="failure"),dict(path="wrong"),dict(head_repository={"full_name":"other"})):
            with self.assertRaises(ValueError):
                verify_run(dict(run, **change), repository, sha)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "in"
            dest = Path(folder) / "checked"
            checks = Path(folder)/"receipts"
            for name, ending in NAMES.items():
                path = root / name
                path.mkdir(parents=True)
                asset = path / f"Reflow-{TAG[1:]}-native-{ending}"
                asset.write_bytes(b"test")
                (path/"SHA256SUMS").write_text(digest(asset)+"  "+asset.name+"\n")
                folder_for_check = checks/("verified-"+name)
                folder_for_check.mkdir(parents=True)
                (folder_for_check/"receipt.json").write_text(json.dumps(receipt(sha,17,asset.name,digest(asset),45,records(ending))))
            assemble(root, dest, sha,checks=checks,build=17,verification_run=45)
            report = json.loads((dest/"CHECKS.json").read_bytes())
            self.assertEqual((report["source"],report["verification_run"],report["build"]), (sha,45,17))
            self.assertEqual(len(report["installers"]),3)
            self.assertEqual((dest/"RESULTS.html").read_bytes(),
                             (Path(__file__).resolve().parents[1]/"evidence/simulation/results.html").read_bytes())
            self.assertIn(digest(dest/"RESULTS.html")+"  RESULTS.html", (dest/"SHA256SUMS").read_text())
            self.assertEqual(report["installers"][asset.name]["checks"],records(ending))
            self.assertIn(digest(dest/"CHECKS.json")+"  CHECKS.json", (dest/"SHA256SUMS").read_text())
            with self.assertRaisesRegex(ValueError,"exact bytes tested"):
                assemble(root, Path(folder)/"other-run", sha, checks=checks, build=17,verification_run=46)
            record = dict(tag_name=TAG, target_commitish=sha, prerelease=True, assets=[
                dict(name=p.name, state="uploaded", digest="sha256:"+digest(p)) for p in dest.iterdir()])
            validate_release(record, dest, sha)
            record["assets"][0]["digest"] = "different"
            with self.assertRaises(ValueError):
                validate_release(record, dest, sha)
            asset.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                assemble(root,Path(folder)/"second",sha,checks=checks,build=17,verification_run=45)
            # A replacement can have a self-consistent new SHA256SUMS file.
            (asset.parent/"SHA256SUMS").write_text(digest(asset)+"  "+asset.name+"\n")
            with self.assertRaisesRegex(ValueError,"exact bytes tested"):
                assemble(root,Path(folder)/"third",sha,checks=checks,build=17,verification_run=45)

    def test_no_retargeting_or_unverified_release(self):
        sha = "a"*40
        self.assertFalse(verify_tag([],sha,allow_missing=True))
        with self.assertRaises(ValueError):
            verify_tag([],sha)
        def tag(revision):
            return [{"ref":"refs/tags/"+TAG, "object":{"type":"commit","sha":revision}}]
        self.assertTrue(verify_tag(tag(sha),sha))
        for permitted in (False,True):
            with self.assertRaises(ValueError):
                verify_tag(tag("b"*40),sha,allow_missing=permitted)
