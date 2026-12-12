from pathlib import Path
import tempfile
import unittest

from tools.release import NAMES, assemble, digest, verify_run, validate_release, TAG


class Release(unittest.TestCase):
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
            for name, ending in NAMES.items():
                path = root / name
                path.mkdir(parents=True)
                asset = path / f"Reflow-{TAG[1:]}-native-{ending}"
                asset.write_bytes(b"test")
                (path/"SHA256SUMS").write_text(digest(asset)+"  "+asset.name+"\n")
            assemble(root, dest, sha)
            record = dict(tag_name=TAG, target_commitish=sha, prerelease=True, assets=[
                dict(name=p.name, state="uploaded", digest="sha256:"+digest(p)) for p in dest.iterdir()])
            validate_release(record, dest, sha)
            record["assets"][0]["digest"] = "different"
            with self.assertRaises(ValueError):
                validate_release(record, dest, sha)
            asset.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                assemble(root, Path(folder) / "second", sha)
