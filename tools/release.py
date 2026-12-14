"""Assemble only three independently verified installers for the current SHA."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from reflow import __version__
from reflow.models import CATALOG
from reflow.guidance import LINUX_WORKER, REPEAT_WORKERS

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


PROBES = {f"{api}.{kind}" for api in ("chat","messages","responses")
          for kind in ("text","schema","tools","cancel")}
WORKERS = {"qwen3-06b/llama","qwen35-08b/llama","qwen35-08b/magnitude"}


def verify_integrity(data):
    require(isinstance(data,dict) and set(data)=={"reference","rows"}, "missing integrity evidence")
    ref, rows = data["reference"], data["rows"]
    require(isinstance(ref,dict) and set(ref)=={"sha256","completion_tokens","prompt_tokens"}
            and isinstance(ref["sha256"],str) and re.fullmatch("[0-9a-f]{64}",ref["sha256"])
            and type(ref["completion_tokens"]) is int and ref["completion_tokens"] >= 2
            and type(ref["prompt_tokens"]) is int and ref["prompt_tokens"] > 0, "invalid reference")
    require(isinstance(rows,list) and len(rows)==6, "incomplete integrity checks")
    for row,phase in zip(rows,("prefill","decode")*3):
        require(isinstance(row,dict) and set(row)=={"phase","observed","result","cancellations"}
                and row["phase"]==phase and row["result"]==ref and row["cancellations"]==1
                and type(row["cancellations"]) is int, "interruption mismatch")
        point = row["observed"]
        require(isinstance(point,dict) and all(type(v) is int for v in point.values())
                and (set(point)=={"prefill","prompt"} and 0 < point["prefill"] < point["prompt"]
                     if phase=="prefill" else set(point)=={"visible_chunks"} and point["visible_chunks"]>=2),
                "unobserved interruption boundary")


def receipt(sha, build, filename, checksum, verification_run, checks, *, historical=False):
    """Validate both package identity and the exact scope of installed tests."""
    require(re.fullmatch("[0-9a-f]{40}",sha) and re.fullmatch("[0-9a-f]{64}",checksum)
            and type(build) is int and build > 0, "invalid verification receipt")
    require(filename in {f"Reflow-{__version__}-native-{s}" for s in NAMES.values()},
            "unexpected installer")
    require(type(verification_run) is int and verification_run > 0 and
            isinstance(checks,dict) and set(checks) == WORKERS, "missing installed checks")
    for label, record in checks.items():
        model, engine = label.split("/")
        if record == "unqualified for capacity":
            require(historical and filename.endswith("macos.pkg") and engine == "magnitude",
                    "unexpected capacity refusal")
            continue
        fields = {"weights","worker","context","prefill","concurrency","rounds"}
        if engine == "magnitude" and not historical:
            fields.update(("integrity","repeat_hint","tool_hint"))
        require(isinstance(record,dict) and set(record)==fields, "invalid check record")
        if "integrity" in fields:
            verify_integrity(record["integrity"])
            system=("darwin" if filename.endswith("macos.pkg") else
                    "win32" if filename.endswith("windows.zip") else "linux")
            expected = LINUX_WORKER if system == "linux" else REPEAT_WORKERS[system]
            require(record["repeat_hint"] is True and record["worker"] == expected
                    and record["tool_hint"] == ("separate" if system == "linux" else "repeat"),
                    "unverified worker or tool hint")
        require(record["weights"] == CATALOG[model]["sha256"] and
                re.fullmatch("[0-9a-f]{64}",record["worker"]), "incorrect model or worker")
        allowed = {(4096,256)}
        if filename.endswith("macos.pkg") and (historical or model == "qwen3-06b"):
            allowed.add((1024,16))
        require((record["context"],record["prefill"]) in allowed and record["concurrency"] == 1,
                "unexpected installed workload")
        require(isinstance(record["rounds"],list) and len(record["rounds"]) == 3, "missing rounds")
        for outcomes in record["rounds"]:
            require(isinstance(outcomes,dict) and set(outcomes) == PROBES, "missing protocol check")
            for key, outcome in outcomes.items():
                require(outcome == "pass" or (historical and engine == "magnitude"
                        and key.endswith(".tools") and outcome == "second lookup missing"),
                        "unexpected installed failure")
    if not historical:
        require(checks["qwen3-06b/llama"]["worker"]==checks["qwen35-08b/llama"]["worker"] and
                checks["qwen35-08b/magnitude"]["worker"]!=checks["qwen35-08b/llama"]["worker"],
                "inconsistent worker identities")
    return dict(source=sha, build=build, asset=filename, sha256=checksum,
                verification_run=verification_run, checks=checks)


def verify_tag(refs, sha, *, allow_missing=False):
    target = "refs/tags/" + TAG
    exact = [r["object"] for r in refs if r["ref"] == target]
    if allow_missing and not exact:
        return False
    require(len(exact)==1 and exact[0]["type"]=="commit" and exact[0]["sha"]==sha,
            "missing tag or incorrect release revision")
    return True


def assemble(artifacts, dest, sha, *, checks, build, verification_run):
    require(re.fullmatch("[0-9a-f]{40}", sha), "full commit required")
    require({p.name for p in artifacts.iterdir()} == set(NAMES), "unexpected archives")
    require({p.name for p in checks.iterdir()} == {"verified-"+name for name in NAMES},
            "a platform test receipt is missing")
    dest.mkdir()
    hashes, installers = {}, {}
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
        tested = checks / ("verified-"+name) / "receipt.json"
        require(tested.is_file() and not tested.is_symlink() and not tested.parent.is_symlink(),
                "missing verification receipt for "+name)
        observed = json.loads(tested.read_bytes())
        require(observed == receipt(sha,build,asset,entry,verification_run,observed.get("checks")),
                "installer differs from the exact bytes tested on "+name)
        installers[asset] = dict(sha256=entry, checks=observed["checks"])
        shutil.copyfile(path, dest / asset)
        require(digest(dest / asset) == entry, "failed to stage installer bytes")
        hashes[asset] = entry
    report = dict(source=sha,build=build,verification_run=verification_run,installers=installers)
    (dest / "CHECKS.json").write_bytes((json.dumps(report,indent=2,sort_keys=True)+"\n").encode())
    hashes["CHECKS.json"] = digest(dest / "CHECKS.json")
    from tools.result_view import ROOT, render
    page = render().encode()
    require(page == (ROOT/"simulation/results.html").read_bytes(), "unverified research report")
    (dest / "RESULTS.html").write_bytes(page)
    hashes["RESULTS.html"] = digest(dest / "RESULTS.html")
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
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-id", type=int)
    mode.add_argument("--stage-build", type=int)
    mode.add_argument("--release-id", type=int)
    parser.add_argument("--seal-draft", action="store_true")
    args = parser.parse_args()
    def api(suffix):
        return json.loads(subprocess.check_output(["gh", "api", f"repos/{args.repo}/{suffix}"]))
    require(api("commits/main")["sha"] == args.revision, "source branch moved")
    if args.run_id:
        prefix = f"actions/runs/{args.run_id}"
        verify_run(api(prefix), args.repo, args.revision)
        verify_artifacts(api(prefix+"/artifacts")["artifacts"], args.revision)
    elif args.stage_build:
        assemble(Path("installers"),Path("deliver"),args.revision,checks=Path("checks"),
                 build=args.stage_build,verification_run=int(os.environ["GITHUB_RUN_ID"]))
        verify_tag(api("git/matching-refs/tags/"+TAG),args.revision,allow_missing=True)
    elif args.release_id:
        release = api(f"releases/{args.release_id}")
        validate_release(release,Path("deliver"),args.revision)
        require(release["draft"]==args.seal_draft,"unexpected draft state")
        refs = api("git/matching-refs/tags/"+TAG)
        if args.seal_draft and not verify_tag(refs,args.revision,allow_missing=True):
            # GitHub can defer creating a draft's tag until publication.
            # Create it once, only for fully verified assets. Never move it.
            subprocess.run(["gh","api","--method","POST",f"repos/{args.repo}/git/refs",
                            "-f","ref=refs/tags/"+TAG,"-f","sha="+args.revision],check=True)
            refs = api("git/matching-refs/tags/"+TAG)
        verify_tag(refs,args.revision)
    else:
        parser.error("positive run or release identifier required")


if __name__ == "__main__":
    main()
