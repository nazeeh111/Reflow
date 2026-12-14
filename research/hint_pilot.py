"""Development questions only. A template candidate still needs a separate held-out study."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import time

from reflow.client import status_at, strict_json
from reflow.guidance import REPEAT_HINT, repeat_turn
from reflow.models import digest, Library
from reflow.protocols import PATHS, require
from tools.installed import interruption_checks
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from tools.release import verify_integrity
from . import host_calls, linux_startup, platform_calls
from .measure import distribution, identity, Pulse
from .repeat_calls import covered
from .slots import sample, WORKER

PREVIOUS=8171725147134074814
MODEL=host_calls.MODEL
HINTS={
    "base":None,
    "repeat":REPEAT_HINT,
    "separate":"Each call handles one input. Return all required function calls in order in this response.",
    "count":("Respect the number of calls the user requested. Emit one function call for each input "
             "and keep the requested order, even if the function is the same."),
}
ORDER=(0,1,3,2)
SPEC=dict(study="hint-pilot",model=MODEL,worker=host_calls.linux.WORKERS["linux"],
          weights=host_calls.SPEC["weights"],hints=HINTS,context=4096,slots=1,prefill=256,
          tuning=2,offers=192,max_rss=3<<30,max_gap=.25,max_wake_ms=50,deadline_s=60,
          original_panel=5,original_seed=str(PREVIOUS),network="Linux loopback only")


def development():
    """Two historical misses, four rounds of doublets, one single, one triple, four transfers."""
    for c,b in linux_startup.bodies([420,909],False):
        if not c["isolated"] and c["route"]=="gateway" and c["function"]!="read_item":
            yield c,b
    for c,b in host_calls.jobs(PREVIOUS,5):
        if c["variant"]!="isolated":
            continue
        if c["round"] in (0,12) or c["round"] in (1,5,11) and len(c["expected"])==2:
            yield c,b


def instruction(api,body,hint):
    if hint is None:
        return body
    new=repeat_turn(PATHS[api],body)
    require(new is not None and len(json.dumps(body).encode())<=1024,"outside the calibrated profile")
    if api=="chat":
        new["messages"][0]["content"]=hint
    else:
        new["system" if api=="messages" else "instructions"]=hint
    return new


def jobs():
    for index,(item,original) in enumerate(development()):
        for j in ORDER:
            variant=list(HINTS)[(index+j)%4]
            body=dict(original)
            if "cache_salt" in body:
                body["cache_salt"]=f"development-{index}-{variant}"
            request=instruction(item["api"],body,HINTS[variant])
            yield dict(index=index,api=item["api"],variant=variant,expected=item["expected"],
                       parameter=item.get("parameter","n"),function=item["function"],
                       request_id=identity(request)),request


def run(home,path):
    def verified():
        return (isolation() and os.geteuid()!=0 and digest(WORKER)==SPEC["worker"]
                and Library(home).load(MODEL)["sha256"]==SPEC["weights"])
    require(verified(),"unverified worker or model")
    cfg=dict(SPEC,cpu=cpu_name(),logical=os.cpu_count(),revision=os.environ["REFLOW_REVISION"])
    with path.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        start=time.perf_counter()
        with server(home,MODEL,"product",4096,1,tuning=2) as (port,key,pid,ready):
            state=status_at(port,key)
            require(state["worker_sha256"]==SPEC["worker"] and state["sha256"]==SPEC["weights"]
                    and state["repeat_hint"] is False and state["device"]=="cpu" and state["threads"] is None
                    and state["tuning_seconds"]==2 and state["engine"]=="magnitude" and
                    [state["workload"][k] for k in ("context","concurrency","prefill")]==[4096,1,256],
                    "unexpected profile")
            emit(dict(ready_s=ready,session_hash=identity(state["session"])))
            emit(dict(integrity=interruption_checks(port,key,MODEL)))
            begin=time.perf_counter()
            with Pulse() as clock, sample(pid) as tree:
                for case,body in jobs():
                    emit(dict(offer=platform_calls.ask(port,key,case,body)))
            end=status_at(port,key)
            emit(dict(window_s=time.perf_counter()-begin,host=distribution(clock.delay),
                      peak_rss=max((v for _,v in tree.values),default=0),**tree.coverage(),
                      stable=state["session"]==end["session"] and state["worker_sha256"]==end["worker_sha256"]))
        emit(dict(verified_end=verified(),elapsed_s=time.perf_counter()-start))


def monitored(window,elapsed):
    """Require both plausible counts and complete coverage on the tree and timer."""
    samples=window["rss_samples"]
    wake=window["host"]
    gap=window["max_rss_gap_s"]
    return bool(window["rss_complete"] is True and window["sampler_error"] is None
                and type(window["peak_rss"]) is int and 0<window["peak_rss"]<=SPEC["max_rss"]
                and type(samples) is int and samples>=2 and (samples-2)*.05<=elapsed+.05
                and type(gap) in (int,float) and 0<gap<=SPEC["max_gap"] and (samples-1)*gap>=elapsed
                and covered(wake,elapsed) and wake["p99"]<=SPEC["max_wake_ms"]
                and (wake["n"]-1)*.05<=elapsed)


def check_offer(r,task):
    require(identity({k:r[k] for k in task})==identity(task) and type(r["elapsed_s"]) in (int,float)
            and math.isfinite(r["elapsed_s"]) and r["elapsed_s"]>0,"unmatched prompt, order or time")
    require(all(type(c["right_function"]) is bool and (c["n"] is None or type(c["n"]) is int)
                for c in r["calls"]),"invalid arguments")
    if r["error"] is None:
        require(type(r["http_status"]) is int and r["http_status"]==200
                and type(r["queue_ms"]) in (int,float) and 0<=r["queue_ms"]<=1000*r["elapsed_s"]+.01,
                "missing queue or status")


def grade(data):
    require(len(data)==197 and data[-1]["verified_end"] is True,"incomplete pilot")
    cfg=data[0]["configuration"]
    require(identity(cfg)==data[0]["id"] and all(cfg[k]==v for k,v in SPEC.items())
            and re.fullmatch("[a-f0-9]{40}",cfg["revision"]) and cfg["cpu"]!="unknown"
            and cfg["logical"]==4 and re.fullmatch("[a-f0-9]{64}",data[1]["session_hash"])
            and data[1]["ready_s"]>0,"changed CPU or profile")
    verify_integrity(data[2]["integrity"])
    window=data[-2]
    elapsed=window["window_s"]
    require(window["stable"] is True and data[-1]["elapsed_s"]>=data[1]["ready_s"]+elapsed
            and 0<elapsed and all(t["elapsed_s"]>0 for t in (i["offer"] for i in data[3:-2]))
            and elapsed>=sum(i["offer"]["elapsed_s"] for i in data[3:-2]),"impossible session")
    eligible=monitored(window,elapsed)
    arms={k:[] for k in HINTS}
    for row,(task,_) in zip(data[3:-2],jobs(),strict=True):
        r=row["offer"]
        check_offer(r,task)
        arms[r["variant"]].append(r)
    reports={}
    for name,offers in arms.items():
        right=list(map(platform_calls.correct,offers))
        signature=lambda r:[(c["n"],c["right_function"]) for c in r["calls"]]
        losses=sum(any(platform_calls.correct(arms[key][i]) for key in ("base","repeat")) and not v
                   for i,v in enumerate(right))
        omitted=sum(not good and bool(r["calls"]) and
                    signature(r)==[(n,True) for n in r["expected"][:len(r["calls"])]]
                    and len(r["calls"])<len(r["expected"]) for good,r in zip(right,offers))
        against=("base","repeat") if name in ("separate","count") else ("base",)
        changed=sum(not v and any(signature(offers[i])!=signature(arms[k][i]) for k in against)
                    for i,v in enumerate(right))
        reports[name]=dict(correct=sum(right),offers=len(offers),losses=losses,omissions=omitted,changed_errors=changed,
            rejected=sum(r["http_status"] not in (200,None) for r in offers),
            incomplete=sum(r["error"] is not None for r in offers),
            invalid_ids=sum(not platform_calls.valid_call_ids(r) for r in offers),
            late=sum(r["elapsed_s"]>SPEC["deadline_s"] for r in offers),
            by_api={api:sum(v and r["api"]==api for v,r in zip(right,offers)) for api in PATHS},
            errors=dict(Counter(r["function"] for r,v in zip(offers,right) if not v)),
            time_s=distribution(r["elapsed_s"] for r in offers),queue_ms=distribution(r["queue_ms"] for r in offers))
    return dict(cpu=cfg["cpu"],eligible=eligible,summary=reports,measurement=window,
                ready_s=data[1]["ready_s"],elapsed_s=data[-1]["elapsed_s"],serving_gain=False,deploy=False)


def select(sets):
    require(len(sets)==2 and len({d[0]["configuration"]["revision"] for d in sets})==1 and
            len({d[1]["session_hash"] for d in sets})==2,"two different runs required")
    reports=list(map(grade,sets))
    valid=all(r["eligible"] and all(not (a["late"] or a["incomplete"] or a["rejected"] or a["invalid_ids"])
              for a in r["summary"].values()) for r in reports)
    candidates=[]
    for name in ("separate","count"):
        rows=[r["summary"][name] for r in reports]
        if (valid and all(a["losses"]==a["changed_errors"]==0 and a["omissions"]+a["correct"]==a["offers"] for a in rows)
                and any(r["summary"][name]["correct"]>r["summary"]["repeat"]["correct"] for r in reports)):
            candidates.append((sum(r["correct"] for r in rows),-len(HINTS[name]),name))
    return dict(candidate=max(candidates)[-1] if candidates else None,planned=384,serving_gain=False,deploy=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--home",type=Path)
    args=p.parse_args()
    if args.home:
        require(len(args.ledger)==1,"one ledger to collect")
        run(args.home.resolve(),args.ledger[0])
    sets=[list(map(strict_json,path.read_bytes().splitlines())) for path in args.ledger]
    result=select(sets) if len(sets)>1 else grade(sets[0])
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))
