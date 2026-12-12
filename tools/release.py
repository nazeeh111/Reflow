"""Assemble only three independently verified installers for the current SHA."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from reflow import __version__

TAG = "v" + __version__
NAMES = {
    "reflow-linux-X64": "linux-amd64.deb",
    "reflow-macos-ARM64": "macos.pkg",
    "reflow-windows-X64": "windows.zip",
}


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_run(run, repo, sha):
    require(re.fullmatch("[0-9a-f]{40}", sha), "full commit required")
    require(run["conclusion"] == "success" and run["status"] == "completed", "build did not pass")
    require(run["event"] in ("workflow_dispatch", "push") and run["head_branch"] == "main",
            "only a build of main is eligible")
    require(run["head_sha"] == sha and run["head_repository"]["full_name"] == repo,
            "different source or revision")
    require(run["path"] == ".github/workflows/native.yml", "incorrect build workflow")


def verify_artifacts(items, sha):
    require(len(items) == len(NAMES) and {x["name"] for x in items} == set(NAMES),
            "expected one artifact per platform")
    for item in items:
        require(not item["expired"] and item["workflow_run"]["head_sha"] == sha
                and re.fullmatch("sha256:[a-f0-9]{64}", item["digest"]), "unverified build metadata")


def assemble(artifacts, dest, sha):
    require(re.fullmatch("[0-9a-f]{40}", sha), "full commit required")
    require({p.name for p in artifacts.iterdir()} == set(NAMES), "unexpected archives")
    dest.mkdir()
    hashes = {}
    for name, ending in sorted(NAMES.items()):
        folder = artifacts / name
        asset = f"Reflow-{__version__}-native-{ending}"
        path = folder / asset
        require(not folder.is_symlink() and {p.name for p in folder.iterdir()} == {asset, "SHA256SUMS"},
                "unrecognized files in artifact")
        require(all(p.is_file() and not p.is_symlink() for p in folder.iterdir()), "unexpected links")
        entry = digest(path)
        require(path.stat().st_size and (folder / "SHA256SUMS").read_text().splitlines() == [entry+"  "+asset],
                "incorrect installer name or hash")
        shutil.copyfile(path, dest / asset)
        require(digest(dest / asset) == entry, "failed to stage installer bytes")
        hashes[asset] = entry
    (dest / "SOURCE.txt").write_bytes((sha+"\n").encode())
    hashes["SOURCE.txt"] = digest(dest / "SOURCE.txt")
    (dest / "SHA256SUMS").write_bytes("".join(f"{hashes[n]}  {n}\n" for n in sorted(hashes)).encode())
    print((dest / "SHA256SUMS").read_text(), end="")


def validate_release(info, folder, sha):
    require(info["target_commitish"] == sha and info["tag_name"] == TAG and info["prerelease"],
            "wrong release target")
    require(len(info["assets"]) == len(list(folder.iterdir())), "unexpected asset count")
    published = {a["name"]: a["digest"] for a in info["assets"] if a["state"] == "uploaded"}
    require(published == {p.name: "sha256:"+digest(p) for p in folder.iterdir()}, "remote asset mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("revision")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--release-id", type=int)
    args = parser.parse_args()
    def api(suffix):
        return json.loads(subprocess.check_output(["gh", "api", f"repos/{args.repo}/{suffix}"]))
    require(api("commits/main")["sha"] == args.revision, "source branch moved")
    if args.run_id:
        prefix = f"actions/runs/{args.run_id}"
        verify_run(api(prefix), args.repo, args.revision)
        verify_artifacts(api(prefix+"/artifacts")["artifacts"], args.revision)
    elif args.release_id:
        validate_release(api(f"releases/{args.release_id}"), Path("deliver"), args.revision)
    else:
        assemble(Path("installers"), Path("deliver"), args.revision)


if __name__ == "__main__":
    main()
