"""Apple CPU comparison of default buffers and the native --no-repack switch.

Both binaries link the same dynamic libraries. Only synthetic tokens, launch
identities and integrity measurements leave the isolated test profile.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import time
from types import SimpleNamespace

from reflow.client import strict_json
from reflow.models import Library, CATALOG, private_dir
from reflow.protocols import require
from tools import build
from tools.report import SENSITIVE
from . import replay_cpu as cpu
from .measure import identity, file_hash

ROOT=Path(__file__).resolve().parents[1]
MODELS=("qwen3-06b","qwen35-08b")
ARMS=("default","plain")
ORDER=[(m,a,i) for i in range(3) for m in MODELS for a in ARMS[::1 if i%2==0 else -1]]


def source(arm):
    raw=(ROOT/"research/cpu_probe.cpp").read_bytes()
    marker=b"    mp.n_gpu_layers = 0;"
    require(arm in ARMS and raw.count(marker)==1,"wrong instrument")
    if arm=="plain":
        raw=raw.replace(marker,marker+b"\n    mp.use_extra_bufts = false;")
    return raw


def plan():
    return dict(commit=cpu.RUNTIME,weights={m:CATALOG[m]["sha256"] for m in MODELS},
                probes={a:hashlib.sha256(source(a)).hexdigest() for a in ARMS},
                harness=file_hash(ROOT/"research/replay_cpu.py"),settings=dict(slots=2,context=512,
                decoding="greedy",decode_threads=1,prefill_threads=4,timeout=240),
                order=[list(x) for x in ORDER],cpu_only=True)


def build_in(folder):
    path=build.checkout("llama",folder/"llama",False)
    build.check_inputs(path,"llama")
    require(build.git(path,"rev-parse","HEAD")==cpu.RUNTIME,"unmatched source")
    out=folder/"shared"
    build.run("cmake","-S",path,"-B",out,"-DCMAKE_BUILD_TYPE=Release","-DCMAKE_OSX_ARCHITECTURES=arm64",
              "-DBUILD_SHARED_LIBS=ON","-DGGML_NATIVE=OFF","-DLLAMA_BUILD_TESTS=OFF","-DLLAMA_BUILD_EXAMPLES=OFF",
              "-DLLAMA_BUILD_SERVER=OFF","-DLLAMA_BUILD_TOOLS=OFF","-DLLAMA_BUILD_APP=OFF","-DLLAMA_OPENSSL=OFF",
              "-DLLAMA_BUILD_UI=OFF","-DLLAMA_USE_PREBUILT_UI=OFF","-DLLAMA_CONNECT=OFF","-DLLAMA_SUBPROCESS=OFF",
              "-DGGML_OPENMP=OFF","-DGGML_CUDA=OFF","-DGGML_METAL=OFF","-DGGML_ACCELERATE=ON",
              "-DGGML_BACKEND_DL=OFF","-DGGML_CPU_REPACK=ON","-DGGML_CCACHE=OFF")
    build.run("cmake","--build",out,"--config","Release","--target","llama","-j","3")
    lib=out/"bin"
    for arm in ARMS:
        cpp=folder/(arm+".cpp")
        cpp.write_bytes(source(arm))
        build.run("clang++","-arch","arm64","-std=c++17","-O2","-Wall","-Wextra",
                  "-I"+str(path/"include"),"-I"+str(path/"ggml/include"),"-L"+str(lib),
                  "-Wl,-rpath,"+str(lib),"-lllama","-lggml","-lggml-base",cpp,"-o",folder/arm)
    build.check_inputs(path,"llama")


def stage(folder):
    """Estimate the portable backend actually used here, including both slots."""
    from reflow.cli import describe
    from reflow.plan import Workload
    home=private_dir(folder/"profile")
    for name in MODELS:
        spec=CATALOG[name]
        estimate=describe(home,name,Workload(512,2,512),"cpu",download=True,
                          portable=spec["engine"]=="magnitude")
        require(estimate["fit"]=="likely" and estimate["engine"]=="llama","portable model does not fit")
        Library(home).install(name,spec["license"],spec["sha256"])


def measure(folder):
    require(platform.system()=="Darwin" and platform.machine()=="arm64","native Apple Silicon required")
    store=Library(folder/"profile")
    empty=private_dir(folder/"empty")
    require(not list(empty.iterdir()),"expected no runtime plugins")
    def attest():
        for m in MODELS:
            require(store.load(m)["sha256"]==CATALOG[m]["sha256"],"unexpected model")
        return {a:file_hash(folder/a) for a in ARMS}
    binaries=attest()
    initial=plan()
    processor=subprocess.check_output(["sysctl","-n","machdep.cpu.brand_string"],text=True).strip()
    require(re.fullmatch("Apple M[0-9][a-zA-Z0-9 ()]*",processor),"unidentified Apple CPU")
    config=dict(initial,binaries=binaries,system=platform.mac_ver()[0],processor=processor,cores=os.cpu_count(),
                revision=os.environ["GITHUB_SHA"],run=int(os.environ["GITHUB_RUN_ID"]))
    def emit(obj):
        print("APPLE",json.dumps(obj,separators=(",",":"),sort_keys=True,allow_nan=False),flush=True)
    emit(dict(configuration=config,id=identity(config)))
    for name,arm,repeat in ORDER:
        t=time.perf_counter()
        args=SimpleNamespace(probe=folder/arm,model=store.path(name),backends="-",timeout=240)
        item=dict(model=name,arm=arm,repeat=repeat)
        try:
            probe=cpu.Probe(args,"split")
            try:
                args.images=probe.images
                require(args.images and all(p.resolve().parent==folder/"shared/bin" for p in args.images),
                        "nonlocal library")
                item["images"]=cpu.images(args.images)
            finally:
                probe.close()
            item["control"]=cpu.integrity(args,"split")
            require(item["images"]==cpu.images(args.images),"changed library")
        except (OSError,ValueError,RuntimeError,TimeoutError) as e:
            item["failure"]=type(e).__name__
        emit(dict(item,seconds=time.perf_counter()-t))
    emit(dict(verified_end=initial==plan() and binaries==attest()))


def recount(row):
    """Use the fresh-process references even if only part of a trial matched."""
    cases={"interrupted":(0,2),"replay":(0,2),"survivor":(1,3),"reused":(0,2),"prefill":(0,2)}
    require(set(row["checks"])==set(cases),"missing control")
    same=greedy=0
    for label,(slot,n) in cases.items():
        observed,fresh=row["checks"][label]
        require(len(observed)==len(fresh)==n,"unexpected output count")
        for a,b in zip(observed,fresh):
            for x in (a,b):
                require(type(x["slot"]) is int and x["slot"]==slot and type(x["token"]) is int and x["token"]>=0
                        and type(x["logit"]) in (int,float) and math.isfinite(x["logit"])
                        and re.fullmatch("[a-f0-9]{1,16}",x["fingerprint"]) and type(x["eog"]) is bool
                        and re.fullmatch("(?:[a-f0-9]{2})*",x["bytes"]),"malformed numerical control")
            same+=int(a==b)
            greedy+=int(a["token"]==b["token"])
    for a,b in (("replay","interrupted"),("prefill","reused")):
        require(row["checks"][a][1]==row["checks"][b][1],"different fresh answers")
    nums=[row["prompt"],row["prefix_tokens"],*row["post_cancel_hits"],
          *(row[k][f] for k in ("partial","cancel") for f in ("retained","kv_before"))]
    require(all(type(n) is int and n>=0 for n in nums) and row["prompt"]>0,"invalid cache evidence")
    cleared=(row["cancel"]["kv_before"]==row["prompt"]+1 and row["partial"]["kv_before"]==2
             and row["cancel"]["retained"]==row["partial"]["retained"]==0 and row["post_cancel_hits"]==[0,0])
    ok=bool(cleared and row["prefix_tokens"]>=3 and same==11)
    require(row["greedy_equal"] is (greedy==11) and row["fingerprint_equal"] is (same==11)
            and row["integrity"] is ok,"conflicting verdict")
    return dict(greedy=greedy,identical=same,cleared=cleared,prefix_tokens=row["prefix_tokens"],passed=ok)


def public_rows(data):
    """Validate the integer vocabulary IDs separately from free-form token fields."""
    rows=list(map(strict_json,data.splitlines()))
    def inspect(value):
        if isinstance(value,dict):
            if "token" in value:
                require(set(value)=={"token","bytes","eog","slot","logit","fingerprint"}
                        and type(value["token"]) is int and 0<=value["token"]<2**31,
                        "not a numerical prediction")
            return {("vocabulary_id" if k=="token" else k):inspect(v) for k,v in value.items()}
        if isinstance(value,list):
            return [inspect(v) for v in value]
        return value
    require(not SENSITIVE.search(json.dumps(inspect(rows),allow_nan=False)),"unexpected private data")
    return rows


def grade(rows):
    require(len(rows)==len(ORDER)+2 and rows[-1]["verified_end"] is True,"incomplete qualification")
    config=rows[0]["configuration"]
    require(type(config["run"]) is int and config["run"]>0 and type(config["cores"]) is int
            and config["cores"]>0 and re.fullmatch("[a-f0-9]{40}",config["revision"]) and
            re.fullmatch("Apple M[0-9][a-zA-Z0-9 ()]*",config["processor"]),"unexpected host")
    require(identity(config)==rows[0]["id"] and identity({k:config[k] for k in plan()})==identity(plan())
            and set(config["binaries"])==set(ARMS) and len(set(config["binaries"].values()))==2
            and all(re.fullmatch("[0-9a-f]{64}",v) for v in config["binaries"].values()),"wrong inputs")
    results={m:{a:[] for a in ARMS} for m in MODELS}
    images=set()
    for row,expected in zip(rows[1:-1],ORDER,strict=True):
        require(type(row["repeat"]) is int and (row["model"],row["arm"],row["repeat"])==expected
                and 0<row["seconds"]<math.inf,"unexpected launch")
        if "failure" in row:
            rec=dict(passed=False,failure=row["failure"])
        else:
            require(row["images"] and all(re.fullmatch("[0-9a-f]{64}",v) for v in row["images"].values()),
                    "missing image hashes")
            images.add(identity(row["images"]))
            rec=recount(row["control"])
        results[row["model"]][row["arm"]].append(rec)
    require(len(images)==1,"unmatched libraries")
    return dict(results=results,processor=config["processor"],gpu_measured=False,serving_gain=False)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder",type=Path)
    ap.add_argument("--build",action="store_true")
    args=ap.parse_args()
    if args.build:
        build_in(args.folder.resolve())
        stage(args.folder.resolve())
    else:
        measure(args.folder.resolve())
