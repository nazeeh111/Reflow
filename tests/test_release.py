from pathlib import Path
import tempfile
import unittest

import json
from reflow.models import CATALOG
from tools.installed import results_of_round
from tools.release import WORKERS, PROBES, receipt, verify_tag, NAMES, assemble, digest, verify_run, validate_release, TAG


def records():
    return {key:dict(weights=CATALOG[key.split("/")[0]]["sha256"],worker="e"*64,context=4096,
                     prefill=256,concurrency=1,rounds=[dict.fromkeys(PROBES,"pass") for i in range(3)])
            for key in WORKERS}


class Release(unittest.TestCase):
    def test_each_worker_check_is_present_and_tied_to_the_release_run(self):
        linux = f"Reflow-{TAG[1:]}-native-linux-amd64.deb"
        mac = f"Reflow-{TAG[1:]}-native-macos.pkg"
        def check(data, filename=linux):
            return receipt("b"*40,17,filename,"5"*64,45,data)
        data = records()
        native, portable = "qwen35-08b/magnitude","qwen35-08b/llama"
        data[native]["rounds"][0]["chat.tools"] = "second lookup missing"
        self.assertEqual(check(data)["checks"],data)
        data[native] = "unqualified for capacity"
        self.assertEqual(check(data,mac)["checks"][native],"unqualified for capacity")
        with self.assertRaises(ValueError):
            check(data)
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
                (folder_for_check/"receipt.json").write_text(json.dumps(receipt(sha,17,asset.name,digest(asset),45,records())))
            assemble(root, dest, sha,checks=checks,build=17,verification_run=45)
            report = json.loads((dest/"CHECKS.json").read_bytes())
            self.assertEqual((report["source"],report["verification_run"],report["build"]), (sha,45,17))
            self.assertEqual(len(report["installers"]),3)
            self.assertEqual((dest/"RESULTS.html").read_bytes(),
                             (Path(__file__).resolve().parents[1]/"evidence/simulation/results.html").read_bytes())
            self.assertIn(digest(dest/"RESULTS.html")+"  RESULTS.html", (dest/"SHA256SUMS").read_text())
            self.assertEqual(report["installers"][asset.name]["checks"],records())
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
