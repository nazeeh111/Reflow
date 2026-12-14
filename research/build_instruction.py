"""Build a pair of research-only Magnitude workers from a locked source tree."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess

from tools import build
from tools.build import ROOT, check_inputs, checkout, git, hash_file, install, run

TARGET = "inference/engine/chat/src/templates.rs"
BEFORE = "007464241289aff0e82b765d6bb0214afb87bfaec1b600124f34d979dd3fd377"
AFTER = '281df43d175469055c74d62e920d4a3875433df41099610a2b442864a7b6c352'
OLD = b"        apply_tool_selection_instruction(&mut request, choice)?;\n"
NEW = b"""        // Reflow: one available tool can still require several calls.
        // Let the required grammar enforce selection without a count hint.
        if !request.parallel_tool_calls || names.len() != 1 || request.tools.len() != 1 {
            apply_tool_selection_instruction(&mut request, choice)?;
        }
"""
PAIR = ROOT / "build/selection"
ARMS = ("injected","grammar")


def control_overlay():
    # Replay the research pair using only its original overlay. The production
    # template guard occupies the last hunk and must not enter either arm.
    raw = build.PATCH.read_bytes()
    original,marker,_ = raw.partition(b"--- a/"+TARGET.encode()+b"\n")
    digest = hashlib.sha256(original).hexdigest()
    if not marker or digest!="9e48dc5a8fea1ca77ca27cee55349939070b8bd2366bf512505feccee8f86fec":
        raise ValueError("unexpected control patch")
    return digest


def change(raw):
    if raw.count(OLD)!=1:
        raise ValueError("unexpected selection instruction")
    return raw.replace(OLD, NEW)


def route_fixture(arm):
    """Use the real request constructor and pinned Rust adapters before drawing."""
    from .protocols import payload, PATHS
    if arm not in ARMS:
        raise ValueError("unknown arm")
    cases=[]
    for api in PATHS:
        for mode in ("mandatory","automatic","serial"):
            body=payload(api,"qwen35-08b","Call lookup twice in order, first n=4 then n=7.","tools")
            if mode=="automatic":
                del body["tool_choice"]
            if mode=="serial":
                if api=="messages":
                    body["tool_choice"]["disable_parallel_tool_use"]=True
                else:
                    body["parallel_tool_calls"]=False
            cases.append((api,mode,body))
    source=(ROOT/"research/selection_test.rs").read_text()
    return source.replace("@@REQUESTS@@",json.dumps(cases)).replace(
        "@@INJECTED@@",json.dumps(arm=="injected")).encode()


def check_routes(source, dest, jobs, arm):
    test=source/"inference/engine/serving/src/tests.rs"
    if hash_file(test)!="dde8ccde0d0e42f9ca4707819bd0e539c8880f96d25a441d7421ef4e17b00c8c":
        raise RuntimeError("unexpected route fixtures")
    raw=test.read_bytes()
    extended=raw+route_fixture(arm)
    test.write_bytes(extended)
    try:
        cmd=["cargo","test","--locked","--release","-p","magnitude-serving","--target-dir",
             str(dest),"-j",str(jobs),"--lib","reflow_selection_visibility"]
        env=os.environ.copy()
        env.pop("REFLOW_SINGLE_FUNCTION_GRAMMAR",None)
        if arm=="grammar":
            env["REFLOW_SINGLE_FUNCTION_GRAMMAR"]="1"
        text=subprocess.check_output(cmd,cwd=source/"inference",text=True,env=env)
        print(text,flush=True)
        if "reflow_selection_visibility" not in text or "test result: ok. 1 passed;" not in text:
            raise RuntimeError("unverified selection route")
        print("Verified tool selection",arm,"three routes and three modes",flush=True)
    finally:
        if test.read_bytes()!=extended:
            raise RuntimeError("external test source edit, preserving working tree")
        test.write_bytes(raw)


def build_pair(jobs):
    source = checkout("magnitude",ROOT/"build/magnitude",offline=False)
    check_inputs(source)
    path = source/TARGET
    raw = path.read_bytes()
    trial = change(raw)
    if hash_file(path)!=BEFORE or hashlib.sha256(trial).hexdigest()!=AFTER:
        raise ValueError("different source input")
    PAIR.mkdir()
    for name in ("LICENSE","NOTICE"):
        install(ROOT/name,PAIR/name)
        if (source/name).exists():
            install(source/name,PAIR/("magnitude-"+name))
    shutil.copytree(ROOT/"runtime/licenses",PAIR/"licenses")
    dest = ROOT/"build/magnitude-target"
    metadata = dict(upstream=git(source,"rev-parse","HEAD"),overlay=control_overlay(),
                    original=BEFORE,modified=AFTER,binaries={},
                    rustc=subprocess.check_output(["rustc","--version"],cwd=source/"inference",text=True).strip())
    run("git","apply","--exclude="+TARGET,build.PATCH,cwd=source)
    try:
        for arm,body in zip(ARMS,(raw,trial)):
            if path.read_bytes()!=raw:
                raise RuntimeError("unexpected source edit")
            if body!=raw:
                path.write_bytes(body)
            folder = PAIR/arm
            folder.mkdir()
            command = ["cargo","build","--locked","--release","--package","magnitude-engine-cli",
                       "--bin","magnitude-engine","--target-dir",dest,"-j",jobs]
            build.notices.build(command,source/"inference",folder/"magnitude-THIRD-PARTY.txt")
            install(dest/"release/magnitude-engine",folder/"reflow-engine")
            metadata["binaries"][arm]=hash_file(folder/"reflow-engine")
            check_routes(source,dest,jobs,arm)
            if path.read_bytes()!=body:
                raise RuntimeError("source changed while compiling")
        for scope in (["--lib"],["--test","optional_tool_calls"]):
            run("cargo","test","--locked","--release","-p","magnitude-chat","--target-dir",
                dest,"-j",jobs,*scope,cwd=source/"inference")
    finally:
        if path.read_bytes() not in (trial,raw):
            raise RuntimeError("source changed externally, preserving working tree")
        path.write_bytes(raw)
        run("git","apply","--reverse","--exclude="+TARGET,build.PATCH,cwd=source)
    check_inputs(source)
    if git(source,"status","--porcelain") or len(set(metadata["binaries"].values()))!=2:
        raise RuntimeError("unrestored source tree or identical workers")
    (PAIR/"control.json").write_text(json.dumps(metadata,sort_keys=True)+"\n")
    print(json.dumps(metadata,sort_keys=True))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs",type=int,default=3)
    parser.add_argument("--verify-production",action="store_true")
    args=parser.parse_args()
    if args.verify_production:
        source=ROOT/"build/magnitude"
        if hash_file(source/TARGET)!="2446c98b25bf565d4461abd7fd2c3d1fdac0080335661036b9c022cb99645a13":
            raise RuntimeError("production overlay missing")
        for arm in ARMS:
            check_routes(source,ROOT/"build/magnitude-target",args.jobs,arm)
    else:
        build_pair(args.jobs)
