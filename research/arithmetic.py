"""Inspect the Q8_0 desktop calibration failure on an isolated disposable CPU."""
from __future__ import annotations

import argparse
import itertools
import json
import os
from pathlib import Path
import random
import re
import secrets
import time

from reflow import client
from reflow.conformance import local_check
from reflow.models import CATALOG, Library
from reflow.plan import Workload
from reflow.protocols import decode, payload, require
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .measure import identity

MODEL,ALIAS="qwen3-06b","checked"
WORKER="8b51ab300d8da265f9bf6c19f388330a7d965873b411f01bef21f07890e2139a"
WEIGHTS=CATALOG[MODEL]["sha256"]
VARIANTS=("original","digits","schema")
FIRST=((1,1),(2,4),(3,3))


def body(variant,a,b):
    prompts={"original":f"Return only the integer result of {a} + {b}.",
             "digits":f"What is {a} + {b}? Answer with digits only and no other text.",
             "schema":f"Return a JSON object with the integer sum of {a} + {b} in the field n."}
    return payload("chat",ALIAS,prompts[variant],"schema" if variant=="schema" else "text",32)


def decode_number(text,variant):
    if variant!="schema":
        return int(text.strip()) if re.fullmatch("0|[1-9][0-9]{0,4}",text.strip()) else None
    try:
        v=client.strict_json(text)
    except (ValueError,RecursionError):
        return None
    return v["n"] if isinstance(v,dict) and set(v)=={"n"} and type(v["n"]) is int else None


def shape(text):
    # Never export arbitrary text from the worker.
    s=text.strip()
    return dict(chars=len(s),math=s if re.fullmatch(r"[0-9 +*=.()$\-]{1,60}",s) else None,
                numbers=re.findall(r"[0-9]{1,5}",s)[:8],thinking="<think>" in s or "</think>" in s,
                fingerprint=identity(text))


def jobs(seed):
    order=list(itertools.permutations(VARIANTS))
    rng=random.Random(seed)
    pool=[case for case in itertools.product(range(1,10),repeat=2) if case not in FIRST]
    for i,(a,b) in enumerate(list(FIRST)+rng.sample(pool,12)):
        for v in order[max(0,i-len(FIRST))%6]:
            yield dict(index=i,variant=v,a=a,b=b,request=identity(body(v,a,b)))


def run(home,path):
    require(isolation() and os.geteuid()!=0,"disconnected disposable runner required")
    lib=Library(home)
    spec=lib.load(MODEL)
    require(spec["sha256"]==WEIGHTS,"unexpected weights")
    info=lib.install(ALIAS,spec["license"],WEIGHTS,lib.path(MODEL))
    with path.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        cfg=dict(model=ALIAS,weights=WEIGHTS,worker=WORKER,revision=os.environ["REFLOW_REVISION"],
                 device="cpu",cpus=os.cpu_count(),hardware=cpu_name(),network="Linux loopback only",
                 context=1024,prefill=256,slots=1,version=client.CALIBRATION_VERSION)
        emit(dict(configuration=cfg,id=identity(cfg)))
        with server(home,ALIAS,"product",1024,1) as (port,key,_,startup):
            status=client.status_at(port,key)
            require(status["engine"]=="llama" and status["sha256"]==WEIGHTS
                    and status["worker_sha256"]==WORKER,"wrong calibration worker")
            report=local_check(home,ALIAS,port)
            emit(dict(ready_s=startup,passed=report["passed"],checks=len(report["results"])))
            require(report["stable"] and report["passed"] and len(report["results"])==12,"mixed checks failed")
            first=client.calibrate(home,port,info,Workload(1024,1),"cpu")
            emit(dict(calibration=first["timing"]))
            seed=secrets.randbits(63)
            emit(dict(draw=seed))
            for task in jobs(seed):
                v=task["variant"]
                request=body(v,task["a"],task["b"])
                observed={}
                start=time.perf_counter()
                try:
                    result=decode(client.post(port,key,"/v1/chat/completions",request,timeout=60,
                                              observation=observed),"chat")
                    require(not result["calls"],"unexpected tool")
                    text=result["text"]
                    out=dict(value=decode_number(text,v),shape=shape(text))
                except Exception as exc:
                    out=dict(value=None,error=type(exc).__name__)
                emit(dict(task=task,elapsed_s=time.perf_counter()-start,**observed,**out))
            end=client.status_at(port,key)
            emit(dict(verified_end=isolation() and lib.load(ALIAS)["sha256"]==WEIGHTS and
                      all(status[k]==end[k] for k in ("model","session","worker_sha256","device","workload"))))


def review(data):
    require(len(data)==50 and data[-1]=={"verified_end":True},"invalid arithmetic trial")
    cfg=data[0]["configuration"]
    require(data[0]["id"]==identity(cfg) and cfg["weights"]==WEIGHTS and cfg["worker"]==WORKER
            and (cfg["slots"],cfg["context"],cfg["prefill"],cfg["device"])==(1,1024,256,"cpu")
            and cfg["network"]=="Linux loopback only" and data[1]["passed"] is True and data[1]["checks"]==12
            and data[2]["calibration"]["attempts"]==3,"unmatched calibration setup")
    totals={v:dict(original=0,new=0,completed=0) for v in VARIANTS}
    for task,row in zip(jobs(data[3]["draw"]),data[4:-1],strict=True):
        require(task==row["task"] and row["elapsed_s"]>0,"altered task")
        t=totals[task["variant"]]
        if row.get("error") is None:
            require(row["http_status"]==200 and 0<=row["queue_ms"]<=row["elapsed_s"]*1000+.1,"incomplete")
            t["completed"]+=1
            if type(row["value"]) is int and row["value"]==task["a"]+task["b"]:
                t["original" if task["index"]<3 else "new"]+=1
    return dict(totals=totals,diagnostic=True,serving_gain=False,gpu_measured=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path",type=Path)
    parser.add_argument("--home",type=Path)
    opts=parser.parse_args()
    if opts.home:
        run(opts.home.resolve(),opts.path)
    print(json.dumps(review(list(map(client.strict_json,opts.path.read_bytes().splitlines()))),indent=2))
