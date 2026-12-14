"""Compare fixed prefill limits in the same two CPU workers. No model selection."""
from __future__ import annotations

import argparse
import itertools
import json
import os
from pathlib import Path
import re
import time

from reflow.models import Library, digest, private_dir
from reflow.protocols import require
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .direct_integrity import check_direct
from .frozen import snapshot, copy_snapshot
from .measure import identity, distribution
from .paired import Setup
from .repeat_calls import exact_interval
from . import sampling as s

MODES=("unsampled","reflow")
STEPS=(256,128,512)
ARMS=tuple(Setup(mode,step,1,None) for step in STEPS for mode in MODES)
# Each treatment occupies each position once. Each ordered neighbor occurs once.
ORDER=(0,1,5,2,4,3)
RANGE=range(6)
SPEC=dict(s.SPEC,study="prefill",prefill=list(STEPS),orders=list(ORDER),sampler=["always_off",None],
          binaries={k:s.BINARIES[k] for k in MODES},rounds=6,planned=576,reuse=False)


def layout(i):
    return [ARMS[(j+i)%6] for j in ORDER]


def excluded():
    used=s.previous()
    for tag in ("sampling-a","sampling-b"):
        path=Path(__file__).resolve().parents[1]/"evidence/serving"/(tag+".jsonl")
        used.update(r["seed"] for r in s.read(path) if "draw" in r)
    require(len(used)==30,"prior sampling draws changed")
    return used


def run(home,output):
    def checked():
        return (isolation() and os.geteuid()!=0 and [digest(p) for p in s.BINS]==[s.STOCK,s.REFLOW]
                and Library(home).load(s.MODEL)["sha256"]==s.WEIGHTS)
    require(checked(),"unverified preparation")
    cfg=dict(SPEC,revision=os.environ["REFLOW_REVISION"],hardware=cpu_name(),cpu_count=os.cpu_count())
    root=private_dir(home/"prefill")
    base=root/"base"
    require(not base.exists(),"expected a new calibration")
    private_dir(base)
    with output.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        for step in STEPS:
            start=time.perf_counter()
            with server(home,s.MODEL,"unsampled",s.CONTEXT,1,step,tuning=s.DIRECT_TUNING_SECONDS,exact_cache=base):
                pass
            emit(dict(preparation=step,seconds=time.perf_counter()-start,calibrated=snapshot(base)))
        original=snapshot(base)
        sequence=itertools.count()
        def copy():
            return copy_snapshot(base,root/f"run-{next(sequence)}",original)
        for arm in ARMS:
            start=time.perf_counter()
            controls=check_direct(home,s.MODEL,arm,s.CONTEXT,cache_factory=copy)
            emit(dict(integrity=arm.mode,seconds=time.perf_counter()-start,check=controls))
            require(controls["passed"],"integrity failure before held-out offers")
        used=excluded()
        for i in RANGE:
            entry=s.distinct_draw(i,used)
            used.add(entry["seed"])
            emit(dict(entry,wire=entry["wire"][0]))
            for arm in layout(i):
                emit(s.run_trial(home,arm.mode,False,i,entry["seed"],copy(),original,
                                 prefill=arm.prefill,stage="prefill"))
        emit(dict(verified_end=checked() and snapshot(base)==original))


def digest_valid(cache):
    return (all(type(cache[k]) is int and cache[k]>0 for k in ("count","bytes"))
            and re.fullmatch("[a-f0-9]{64}",cache["sha256"]))


def grade(records):
    require(len(records)==53 and records[-1]=={"verified_end":True},"incomplete study")
    cfg=records[0]["configuration"]
    require(identity(cfg)==records[0]["id"] and all(cfg[k]==v for k,v in SPEC.items())
            and re.fullmatch("[a-f0-9]{40}",cfg["revision"]) and cfg["hardware"]!="unknown"
            and type(cfg["cpu_count"]) is int and cfg["cpu_count"]>0,"changed study")
    for n,prep in zip(STEPS,records[1:4],strict=True):
        require(prep["preparation"]==n and prep["seconds"]>0 and digest_valid(prep["calibrated"]),
                "missing calibration")
    original=records[3]["calibrated"]
    integrity=records[4:10]
    s.integrity(integrity,configs=ARMS)
    refs=len({identity(r["expected"]) for panel in integrity for r in panel["check"]["results"]})
    used=excluded()
    history={arm:{p:[] for p in s.PHASES} for arm in ARMS}
    costs={arm:[] for arm in ARMS}
    for i in RANGE:
        pos=10+7*i
        entry=records[pos]
        seed=entry["seed"]
        require(entry==dict(draw=i,seed=seed,wire=s.draw(i,seed)["wire"][0]) and seed not in used
                and len(set(entry["wire"]))==8,"changed or repeated draw")
        used.add(seed)
        tasks=s.workload(seed,False)
        for arm,item in zip(layout(i),records[pos+1:pos+7],strict=True):
            t=item["trial"]
            require(item["reuse"] is False and item["mode"]==arm.mode and item["before"]==original
                    and digest_valid(item["after"]) and t["stage"]=="prefill" and t["settings"]==vars(arm)
                    and t["index"]==i and t["name"]==arm.name and t["workload_id"]==identity(tasks)
                    and [p["phase"] for p in t["phases"]]==list(s.PHASES),"unmatched setting or arrival")
            costs[arm].append(item)
            allowed=s.trial_eligible(item)
            for p in t["phases"]:
                history[arm][p["phase"]].append(s.score_phase(p,tasks,False,allowed))
    results={}
    for arm,phases in history.items():
        series={}
        for label,runs in phases.items():
            metrics=s.summarize(runs)
            require(metrics["arrivals"]==48,"missing requests")
            series[label]=dict(metrics,prompt_ms=distribution((r.get("timings") or {}).get("prompt_ms")
                               for p in runs for r in p["rows"]))
        series.update(launch_s=distribution(x["trial"]["startup_s"] for x in costs[arm]),
                      total_s=sum(x["trial"]["cost_s"] for x in costs[arm]),
                      peak_tree_rss=max(x["coverage"]["peak_rss"] for x in costs[arm]),
                      worst_tree_wake_ms=distribution(x["coverage"]["host_ms"]["p99"] for x in costs[arm])["max"],
                      missing_tree_wake=sum(x["coverage"]["host_ms"]["p99"] is None for x in costs[arm]),
                      failures=sum(bool(x["trial"]["failure"]) for x in costs[arm]),
                      cache_unchanged=sum(x["after"]==original for x in costs[arm]))
        results[arm.name]=series
    effects={}
    for mode in MODES:
        a=Setup(mode,256,1,None)
        for step in (128,512):
            b=Setup(mode,step,1,None)
            groups={}
            for label in s.PHASES:
                d=s.contrast(history[a][label],history[b][label])
                bounds=exact_interval(d["delta"])
                groups[label]=dict(d,paired_97_5=bounds,passed=d["passed"] and bounds[0]>0)
            effects[b.name]=groups
    same_step={str(n):{p:s.contrast(*(history[Setup(m,n,1,None)][p] for m in MODES))
                       for p in s.PHASES} for n in STEPS}
    return dict(hardware=cfg["hardware"],revision=cfg["revision"],planned=SPEC["planned"],
                calibration_s=sum(p["seconds"] for p in records[1:4]),integrity_s=sum(x["seconds"] for x in integrity),
                reference_signatures=refs,metrics=results,changes=effects,matched_workers=same_step,
                serving_gain=False,vram=None,tuning_payback=None)


def compare(sets):
    require(len(sets)==2,"two predeclared jobs required")
    reports=list(map(grade,sets))
    draws=[entry for data in sets for entry in data if "draw" in entry]
    require(len({d["seed"] for d in draws})==12 and len({k for d in draws for k in d["wire"]})==96
            and len({r["revision"] for r in reports})==1,"repeated input or changed revision")
    signatures={identity(row["expected"]) for data in sets for panel in data[4:10]
                for row in panel["check"]["results"]}
    candidates=[n for n in (128,512) if len(signatures)==1 and all(r["reference_signatures"]==1
                and r["changes"][Setup(mode,n,1,None).name][p]["passed"]
                for r in reports for mode in MODES for p in s.PHASES)]
    return dict(planned=1152,eligible_prefills=candidates,reference_signatures=len(signatures),
                serving_gain=False,gpu_measured=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--home",type=Path)
    args=p.parse_args()
    if args.home:
        require(len(args.ledger)==1,"one output per job")
        run(args.home.resolve(),args.ledger[0])
    sets=list(map(s.read,args.ledger))
    result=grade(sets[0]) if len(sets)==1 else compare(sets)
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))
    if args.home and any(m[p]["incomplete"] for m in result["metrics"].values() for p in s.PHASES):
        raise SystemExit("incomplete measurements")
