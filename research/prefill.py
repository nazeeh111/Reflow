"""Compare fixed prefill limits in the same two CPU workers. No model selection."""
from __future__ import annotations

import argparse
import hashlib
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
from .repeat_calls import covered, exact_interval
from . import sampling as s

MODES=("unsampled","reflow")
STEPS=(256,128,512)
ARMS=tuple(Setup(mode,step,1,None) for step in STEPS for mode in MODES)
# Each treatment occupies each position once. Each ordered neighbor occurs once.
ORDER=(0,1,5,2,4,3)
RANGE=range(6)
SPEC=dict(s.SPEC,study="prefill",prefill=list(STEPS),orders=list(ORDER),sampler=["always_off",None],
          binaries={k:s.BINARIES[k] for k in MODES},rounds=6,planned=576,reuse=False)


def design(wave=False):
    if not wave:
        return SPEC,STEPS,ARMS
    steps=(256,512,1024)
    spec=dict(SPEC,study="wave",prefill=list(steps))
    return spec,steps,tuple(Setup(m,n,1,None) for n in steps for m in MODES)


def layout(i,arms=ARMS):
    return [arms[(j+i)%6] for j in ORDER]


def excluded(wave=False):
    used=s.previous()
    for tag in ("sampling-a","sampling-b"):
        path=Path(__file__).resolve().parents[1]/"evidence/serving"/(tag+".jsonl")
        used.update(r["seed"] for r in s.read(path) if "draw" in r)
    require(len(used)==30,"prior sampling draws changed")
    if wave:
        for tag in ("prefill-a","prefill-b"):
            path=Path(__file__).resolve().parents[1]/"evidence/serving"/(tag+".jsonl")
            used.update(r["seed"] for r in s.read(path) if "draw" in r)
        require(len(used)==42,"changed prefill draws")
    return used


def run(home,output,wave=False):
    spec,steps,arms=design(wave)
    def checked():
        return (isolation() and os.geteuid()!=0 and [digest(p) for p in s.BINS]==[s.STOCK,s.REFLOW]
                and Library(home).load(s.MODEL)["sha256"]==s.WEIGHTS)
    require(checked(),"unverified preparation")
    cfg=dict(spec,revision=os.environ["REFLOW_REVISION"],hardware=cpu_name(),cpu_count=os.cpu_count())
    root=private_dir(home/spec["study"])
    base=root/"base"
    require(not base.exists(),"expected a new calibration")
    private_dir(base)
    with output.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        for step in steps:
            start=time.perf_counter()
            with server(home,s.MODEL,"unsampled",s.CONTEXT,1,step,tuning=s.DIRECT_TUNING_SECONDS,exact_cache=base):
                pass
            emit(dict(preparation=step,seconds=time.perf_counter()-start,calibrated=snapshot(base)))
        original=snapshot(base)
        sequence=itertools.count()
        def copy():
            return copy_snapshot(base,root/f"run-{next(sequence)}",original)
        for position,arm in enumerate(arms):
            start=time.perf_counter()
            controls=check_direct(home,s.MODEL,arm,s.CONTEXT,cache_factory=copy)
            emit(dict(integrity=arm.mode,seconds=time.perf_counter()-start,check=controls))
            if controls["passed"] is not True:
                emit(stopped(arms,position))
                return
        used=excluded(wave)
        for i in RANGE:
            entry=s.distinct_draw(i,used)
            used.add(entry["seed"])
            emit(dict(entry,wire=entry["wire"][0]))
            for arm in layout(i,arms):
                emit(s.run_trial(home,arm.mode,False,i,entry["seed"],copy(),original,
                                 prefill=arm.prefill,stage=spec["study"]))
        emit(dict(verified_end=checked() and snapshot(base)==original))


def unstarted(arms,remaining_controls):
    """Preserve the remaining plan without drawing inputs or inventing latency."""
    launches=[dict(draw=i,arm=arm.name) for i in RANGE for arm in layout(i,arms)]
    return dict(controls=[a.name for a in remaining_controls],draws=list(RANGE),launches=launches,
                   phases=list(s.PHASES),offers_per_phase=8,offers=len(launches)*len(s.PHASES)*8)


def stopped(arms,position):
    return dict(stopped_at=arms[position].name,unstarted=unstarted(arms,arms[position+1:]))


def digest_valid(cache):
    return (all(type(cache[k]) is int and cache[k]>0 for k in ("count","bytes"))
            and re.fullmatch("[a-f0-9]{64}",cache["sha256"]))


def readiness_stop(records):
    """Recognize only the two archived, before-draw CPU limit failures."""
    root=Path(__file__).resolve().parents[1]/"evidence"/"qualification"
    archive=s.strict_json((root/"linux-records.json").read_bytes())
    original=s.strict_json((root/"linux-dispatch.json").read_bytes())
    cfg=records[0]["configuration"]
    spec,steps,arms=design(True)
    require(len(records)==3 and identity(cfg)==records[0]["id"] and
            identity({k:cfg[k] for k in spec})==identity(spec),"wrong readiness record")
    raw=b"".join((json.dumps(r,sort_keys=True,allow_nan=False,separators=(",",":"))+"\n").encode()
                 for r in records)
    [rec]=[d for d in archive["receipts"] if d["sha256"]==hashlib.sha256(raw).hexdigest()]
    [dispatch]=[d for d in original if d["run"]==rec["run"]]
    [notice]=[d for d in archive["admission"]["messages"] if d["run"]==rec["run"]]
    require(all(rec[k]==v for k,v in dispatch.items()) and
            rec["file"]=="wave.jsonl" and rec["outcome"]=="failure" and rec["attempt"]==1 and
            rec["records"]==3 and rec["revision"]==cfg["revision"] and
            "RuntimeError: unsampled failed readiness with exit 1" in rec["diagnostics"]
            and notice["requested"]==steps[2] and notice["admitted"]==512,"unverified launch failure")
    for n,r in zip(steps[:2],records[1:],strict=True):
        require(r["preparation"]==n and r["seconds"]>0 and digest_valid(r["calibrated"]),
                "invalid prior calibration")
    pending=unstarted(arms,arms)
    return dict(revision=cfg["revision"],hardware=cfg["hardware"],failure="readiness",
                stopped_at="unsampled-1024",requested=notice["requested"],admitted=notice["admitted"],
                planned=spec["planned"],unstarted=pending,completed=0,credits=0,eligible_prefills=[],
                finished_preparation_s=sum(x["seconds"] for x in records[1:]),failed_preparation_s=None,
                integrity_s=None,serving_gain=False,gpu_measured=False,vram=None,tuning_payback=None)


def grade(records):
    if len(records)==3:
        return readiness_stop(records)
    failed=bool(records and "unstarted" in records[-1])
    require((failed and 6<=len(records)<=11) or
            (len(records)==53 and records[-1].get("verified_end") is True),"incomplete study")
    cfg=records[0]["configuration"]
    wave=cfg["study"]=="wave"
    spec,steps,arms=design(wave)
    require(identity(cfg)==records[0]["id"] and all(cfg[k]==v for k,v in spec.items())
            and re.fullmatch("[a-f0-9]{40}",cfg["revision"]) and cfg["hardware"]!="unknown"
            and type(cfg["cpu_count"]) is int and cfg["cpu_count"]>0,"changed study")
    for n,prep in zip(steps,records[1:4],strict=True):
        require(prep["preparation"]==n and prep["seconds"]>0 and digest_valid(prep["calibrated"]),
                "missing calibration")
    original=records[3]["calibrated"]
    if failed:
        position=len(records)-6
        s.integrity(records[4:-2],configs=arms[:position])
        last=records[-2]
        require(last["integrity"]==arms[position].mode and last["check"]["passed"] is False
                and last["check"]["direct_integrity"]==arms[position].name and last["seconds"]>0
                and identity(records[-1])==identity(stopped(arms,position)),"unexplained stop")
        return dict(hardware=cfg["hardware"],revision=cfg["revision"],planned=spec["planned"],
                    failure="integrity",unstarted=records[-1]["unstarted"],completed=0,credits=0,
                    stopped_at=records[-1]["stopped_at"],eligible_prefills=[],serving_gain=False,
                    calibration_s=sum(p["seconds"] for p in records[1:4]),
                    integrity_s=sum(p["seconds"] for p in records[4:-1]),vram=None,tuning_payback=None)
    integrity=records[4:10]
    s.integrity(integrity,configs=arms)
    refs=len({identity(r["expected"]) for panel in integrity for r in panel["check"]["results"]})
    used=excluded(wave)
    history={arm:{p:[] for p in s.PHASES} for arm in arms}
    costs={arm:[] for arm in arms}
    for i in RANGE:
        pos=10+7*i
        entry=records[pos]
        seed=entry["seed"]
        require(entry==dict(draw=i,seed=seed,wire=s.draw(i,seed)["wire"][0]) and seed not in used
                and len(set(entry["wire"]))==8,"changed or repeated draw")
        used.add(seed)
        tasks=s.workload(seed,False)
        for arm,item in zip(layout(i,arms),records[pos+1:pos+7],strict=True):
            t=item["trial"]
            require(item["reuse"] is False and item["mode"]==arm.mode and item["before"]==original
                    and digest_valid(item["after"]) and t["stage"]==spec["study"] and t["settings"]==vars(arm)
                    and t["index"]==i and t["name"]==arm.name and t["workload_id"]==identity(tasks)
                    and [p["phase"] for p in t["phases"]]==list(s.PHASES),"unmatched setting or arrival")
            costs[arm].append(item)
            allowed=s.trial_eligible(item)
            if allowed and wave:
                window=item["coverage"]
                allowed=covered(window["host_ms"],window["elapsed_s"])
            for p in t["phases"]:
                ok=allowed and (not wave or "elapsed_s" in p and covered(p["host_ms"],p["elapsed_s"]))
                history[arm][p["phase"]].append(s.score_phase(p,tasks,False,ok))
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
        contrasts=[(256,n) for n in steps[1:]]
        if wave:
            contrasts.append((512,1024))
        for baseline,step in contrasts:
            a,b=Setup(mode,baseline,1,None),Setup(mode,step,1,None)
            groups={}
            for label in s.PHASES:
                d=s.contrast(history[a][label],history[b][label])
                bounds=exact_interval(d["delta"])
                groups[label]=dict(d,paired_97_5=bounds,passed=d["passed"] and bounds[0]>0)
            effects[b.name if baseline==256 else a.name+"-to-"+b.name]=groups
    same_step={str(n):{p:s.contrast(*(history[Setup(m,n,1,None)][p] for m in MODES))
                       for p in s.PHASES} for n in steps}
    return dict(hardware=cfg["hardware"],revision=cfg["revision"],planned=spec["planned"],
                calibration_s=sum(p["seconds"] for p in records[1:4]),integrity_s=sum(x["seconds"] for x in integrity),
                reference_signatures=refs,metrics=results,changes=effects,matched_workers=same_step,
                serving_gain=False,vram=None,tuning_payback=None)


def compare(sets):
    require(len(sets)==2,"two predeclared jobs required")
    reports=list(map(grade,sets))
    if any(r.get("failure") for r in reports):
        require(len({r["revision"] for r in reports})==1 and
                len({d[0]["configuration"]["study"] for d in sets})==1,"different comparisons")
        setup=[i for i,r in enumerate(reports) if r.get("failure")=="readiness"]
        if setup:
            require(len(setup)==2 and len({identity(d) for d in sets})==2,"both original failures required")
        return dict(planned=1152,eligible_prefills=[],serving_gain=False,gpu_measured=False,
                    unstarted_offers=sum(r.get("unstarted",{}).get("offers",0) for r in reports),
                    readiness_failures=setup,
                    integrity_failures=[i for i,r in enumerate(reports) if r.get("failure")=="integrity"])
    draws=[entry for data in sets for entry in data if "draw" in entry]
    require(len({d["seed"] for d in draws})==12 and len({k for d in draws for k in d["wire"]})==96
            and len({r["revision"] for r in reports})==1,"repeated input or changed revision")
    signatures={identity(row["expected"]) for data in sets for panel in data[4:10]
                for row in panel["check"]["results"]}
    studies={d[0]["configuration"]["study"] for d in sets}
    require(len(studies)==1,"different comparisons")
    wave=studies=={"wave"}
    candidates=[n for n in ((1024,) if wave else (128,512)) if len(signatures)==1 and all(r["reference_signatures"]==1
                and r["changes"][Setup(mode,n,1,None).name][p]["passed"]
                for r in reports for mode in MODES for p in s.PHASES)]
    if wave and candidates:
        if not all(r["changes"][Setup(m,512,1,None).name+"-to-"+Setup(m,1024,1,None).name][p]["passed"]
                   for r in reports for m in MODES for p in s.PHASES):
            candidates=[]
    return dict(planned=1152,eligible_prefills=candidates,reference_signatures=len(signatures),
                serving_gain=False,gpu_measured=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--home",type=Path)
    p.add_argument("--wave",action="store_true")
    args=p.parse_args()
    if args.home:
        require(len(args.ledger)==1,"one output per job")
        run(args.home.resolve(),args.ledger[0],args.wave)
    sets=list(map(s.read,args.ledger))
    result=grade(sets[0]) if len(sets)==1 else compare(sets)
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))
    if args.home and result.get("failure"):
        raise SystemExit("failed cancellation control before held-out offers")
    if args.home and any(m[p]["incomplete"] for m in result["metrics"].values() for p in s.PHASES):
        raise SystemExit("incomplete measurements")
