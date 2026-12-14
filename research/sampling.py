"""Does turning off upstream trace sampling recover the observed latency difference?"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import platform
import re
import secrets
import time

from reflow.client import strict_json
from reflow.models import Library, private_dir, digest
from tools.live import cpu_name, server, DIRECT_TUNING_SECONDS
from tools.offline_codex import isolation
from .audit import require, verify_phase, within_limits
from .codex_pairs import BINS, TreeRSS, MODEL, WEIGHTS
from .direct_integrity import check_direct
from .frozen import copy_snapshot, snapshot
from .measure import Pulse, distribution, identity, paired_interval
from .nvidia import ENGINE_SHA
from .paired import CONTEXT, Setup, pair
from .slots import LIMITS, workload as prior_workload

MODES=("default","unsampled","reflow")
# Both prepared executables in the frozen CPU jobs. A different build needs
# its own explicit provenance before it may enter this comparison.
STOCK="d5bf12837f2ac3b8bb633158ad8eb942476e5518371d3cb5acf31fcb5a464dc3"
REFLOW="eaf95385f8f8edd141a0f5157cfd223534be36c18e905e510a4fcf0f6abcc10f"
BINARIES=dict(default=STOCK,unsampled=STOCK,reflow=REFLOW)
ORDERS=tuple(itertools.permutations(MODES))
PHASES=("cold","warm")
PLANNED=len(ORDERS)*len(PHASES)*2*len(MODES)*8
SPEC=dict(LIMITS,engine=ENGINE_SHA,model=MODEL,weights=WEIGHTS,device="cpu",context=CONTEXT,
          slots=1,prefill=256,tuning=DIRECT_TUNING_SECONDS,planned=PLANNED,rounds=len(ORDERS),
          sampler=[None,"always_off",None],orders=list(MODES),network="Linux loopback only",
          filesystem="uncontrolled",study="sampling",vram=None)


def workload(seed,reuse):
    return [dict(job,observation_s=180) for job in prior_workload(seed,reuse)]


def arm(mode):
    return Setup(mode,256,1,None)


def schedule(i):
    for reuse in ((False,True) if i%2==0 else (True,False)):
        # Each cache setting sees every permutation exactly once.
        for mode in ORDERS[i][::-1 if reuse else 1]:
            yield reuse,mode


def previous():
    folder=Path(__file__).resolve().parents[1]/"evidence"/"serving"
    used=set()
    for study in ("slots","four","primed"):
        for entry in map(strict_json,(folder/(study+".jsonl")).read_bytes().splitlines()):
            if "slot_draw" in entry:
                used.add(entry["slot_draw"])
    return used


def read(path):
    return list(map(strict_json,path.read_bytes().splitlines()))


def draw(i,seed):
    require(type(seed) is int and 0<=seed<2**63,"invalid draw")
    # Match the serializer in research.nvidia.request, including field order.
    encodings=[[hashlib.sha256(json.dumps(job["body"]).encode()).hexdigest()
                for job in workload(seed,reuse)] for reuse in (False,True)]
    return dict(draw=i,seed=seed,wire=encodings)


def distinct_draw(i,seen):
    for _ in range(1000):
        seed=secrets.randbits(63)
        record=draw(i,seed)
        if seed not in seen and len({h for group in record["wire"] for h in group})==16:
            return record
    raise RuntimeError("could not draw a distinct workload")


def complete_usage(row,reuse,maximum):
    inputs,outputs,hits=(row.get(k) for k in ("input_tokens","output_tokens","cached_tokens"))
    if not (all(type(n) is int for n in (inputs,outputs,hits)) and inputs>0 and
            0<outputs<=maximum and 0<=hits<=inputs and (reuse or hits==0)):
        return False
    backend=row.get("timings")
    steps=row.get("progress")
    if not isinstance(backend,dict) or not isinstance(steps,list) or len(steps)<3:
        return False
    counts=[backend.get(k) for k in ("prompt_n","predicted_n","cache_n")]
    if not (all(type(n) is int for n in counts) and counts==[inputs-hits,outputs,hits]):
        return False
    def number(v):
        return type(v) in (int,float) and math.isfinite(v) and v>=0
    dispatch,first,end,wait=(row.get(k) for k in ("dispatch_wait_ms","first_ms","e2e_ms","native_queue_ms"))
    prompt,predicted,ttft=(backend.get(k) for k in ("prompt_ms","predicted_ms","time_to_first_token_ms"))
    if not (all(map(number,(dispatch,first,end,wait,prompt,predicted,ttft)))
            and prompt<=ttft+.001 and dispatch+ttft<=first+.001 and dispatch+prompt+predicted<=end+.001
            and all(isinstance(v,list) and len(v)==2 and number(v[0]) for v in steps)):
        return False
    # Progress is stored to 0.001 ms. Each queued endpoint may have rounded.
    stamps=[step[0] for step in steps]
    return (sorted(stamps)==stamps and dispatch<=stamps[0]+.001 and stamps[-1]<=min(first,end)+.001
            and [v[1] for v in steps]==["preparing","queued"]+["prefill"]*(len(steps)-3)+["generating"]
            and abs(wait-(stamps[2]-stamps[1]))<=.00101)


def account_usage(phase,tasks,reuse):
    """Preserve the transport result, charging absent usage to the original offer."""
    if "elapsed_s" not in phase:
        return phase
    rows=[]
    for row,job in zip(phase["rows"],tasks,strict=True):
        if row["status"]=="complete" and not complete_usage(row,reuse,job["body"]["max_tokens"]):
            row=dict(row,status="invalid_usage",transport_complete=True,correct=False,
                     answer_passed=row["correct"])
        rows.append(row)
    if rows==phase["rows"]:
        return phase
    correct=sum(r["correct"] for r in rows)
    timely=sum(r["correct"] and r["e2e_ms"]<=r["budget_ms"] for r in rows)
    credit=timely if phase["eligible"] else 0
    return dict(phase,rows=rows,correct=correct,failed=len(rows)-correct,on_time=timely,
                credited=credit,goodput_s=credit/phase["elapsed_s"],output_tokens_s=None,
                completed_s=sum(r["status"]=="complete" for r in rows)/phase["elapsed_s"])


def run_trial(home,mode,reuse,i,seed,cache,original,*,prefill=256,stage='sampling'):
    jobs=workload(seed,reuse)
    started=time.perf_counter()
    with TreeRSS(os.getpid()) as tree, Pulse() as timer:
        trial=pair(home,MODEL,Setup(mode,prefill,1,None),jobs,stage,i,exact_cache=cache)
    trial["phases"]=[account_usage(p,jobs,reuse) for p in trial["phases"]]
    for phase in trial["phases"]:
        if "elapsed_s" not in phase:
            for row in phase["rows"]:
                row["abort_ms"]=row.pop("e2e_ms")
    observe=dict(tree.coverage(),elapsed_s=time.perf_counter()-started,host_ms=distribution(timer.delay),
                 peak_rss=max((n for _,n in tree.values),default=0))
    return dict(trial=trial,mode=mode,reuse=reuse,before=original,after=snapshot(cache),coverage=observe)


def experiment(home,output):
    require(isolation() and os.geteuid()!=0 and Library(home).load(MODEL)["sha256"]==WEIGHTS,
            "requires verified offline inputs and an unprivileged user")
    root=private_dir(home/"sampling")
    cache=private_dir(root/"base")
    def binaries():
        return {mode:digest(BINS[int(mode=="reflow")]) for mode in MODES}
    require(binaries()==BINARIES,"prepared binary hashes differ")
    config=dict(SPEC,revision=os.environ["REFLOW_REVISION"],hardware=cpu_name(),
                cpu_count=os.cpu_count(),kernel=platform.release(),binaries=binaries())
    with output.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=config,id=identity(config)))
        start=time.perf_counter()
        with server(home,MODEL,"default",CONTEXT,1,tuning=DIRECT_TUNING_SECONDS,exact_cache=cache):
            pass
        original=snapshot(cache)
        emit(dict(calibrated=original,seconds=time.perf_counter()-start))
        sequence=itertools.count()
        def copy():
            return copy_snapshot(cache,root/f"copy-{next(sequence)}",original)
        for mode in MODES:
            t=time.perf_counter()
            result=check_direct(home,MODEL,arm(mode),CONTEXT,cache_factory=copy)
            emit(dict(integrity=mode,check=result,seconds=time.perf_counter()-t))
            require(result["passed"],"failed cancellation control, no further offers")
        used=previous()
        for i in range(len(ORDERS)):
            entry=distinct_draw(i,used)
            seed=entry["seed"]
            used.add(seed)
            emit(entry)
            for reuse,mode in schedule(i):
                trial=run_trial(home,mode,reuse,i,seed,copy(),original)
                emit(trial)
                print("Round",i,mode,reuse,[p["credited"] for p in trial["trial"]["phases"]],flush=True)
        emit(dict(verified_end=isolation() and binaries()==config["binaries"] and snapshot(cache)==original
                  and Library(home).load(MODEL)["sha256"]==WEIGHTS))


def integrity(items,*,configs=None):
    if configs is None:
        configs=[arm(m) for m in MODES]
    for setup,item in zip(configs,items,strict=True):
        result=item["check"]
        require(item["integrity"]==setup.mode and result["direct_integrity"]==setup.name
                and result["passed"] is True and result["repeat_count"]==3 and item["seconds"]>0,
                "missing worker integrity")
        for i,row in enumerate(result["results"]):
            point=row["observed"]
            phase=("prefill","decode")[i%2]
            ref=row["expected"]
            counts=("prefill","prompt") if phase=="prefill" else ("visible_chunks",)
            require(type(row["repeat"]) is int and row["repeat"]==i//2 and row["boundary"]==phase
                    and row["passed"] is True and row["actual"]==ref and row["seconds"]>0
                    and all(type(point.get(k)) is int for k in counts)
                    and all(type(v.get(k)) is int for v in (row["actual"],ref)
                            for k in ("prompt_tokens","completion_tokens")) and
                    re.fullmatch("[a-f0-9]{64}",ref["sha256"]) and ref["completion_tokens"]>=2 and
                    ref["prompt_tokens"]>0 and (0<point["prefill"]<point["prompt"] if i%2==0
                    else point["visible_chunks"]>=2),"unverified interruption")
        require(len(result["results"])==6 and all(result["results"][n]["expected"]==
                result["results"][n+1]["expected"] for n in range(0,6,2)),"incomplete integrity controls")


def valid(reading):
    if not within_limits(reading,LIMITS):
        return False
    h=reading["host_ms"]
    waits=[h[k] for k in ("min","p50","p95","p99","max")]
    seconds=reading["elapsed_s"]
    return bool(type(h["n"]) is int and type(reading["rss_samples"]) is int and h["n"]>=2
                and type(seconds) in (float,int) and seconds>0 and math.isfinite(seconds)
                and all(type(x) in (float,int) and math.isfinite(x) and x>=0 for x in waits)
                and sorted(waits)==waits and type(reading["peak_rss"]) is int
                and reading["rss_complete"] is True and reading["sampler_error"] is None
                # A phase starts inside the monitoring context. Allow one
                # boundary wake, but never more than n-1 gaps for n readings.
                and (h["n"]-1)*.05<=seconds
                and (h["n"]+1)*(.05+h["max"]/1000)>=seconds
                and (reading["rss_samples"]-1)*reading["max_rss_gap_s"]>=seconds)


def score_phase(record,tasks,reuse,trial_ok):
    if "elapsed_s" not in record:
        require(not trial_ok and record["eligible"] is False and record["credited"]==0
                and record["failed"]==record["arrivals"]==8 and len(record["rows"])==8 and all(
                r["status"]=="worker_error" and r["correct"] is False and r["id"]==j["id"]
                and r["budget_ms"]==j["budget_ms"] and r["abort_ms"]>=0
                and "e2e_ms" not in r for r,j in zip(record["rows"],tasks)),
                "unexplained missing phase")
        return dict(eligible=False,credited=0,rows=[dict(id=j["id"],correct=False,
                    status="worker_error",credit=0) for j in tasks])
    record=account_usage(record,tasks,reuse)
    verify_phase(record,tasks,dict(LIMITS,prompt_reuse=reuse))
    eligible=trial_ok and valid(record)
    elapsed=record["elapsed_s"]
    rows=[]
    for r,j in zip(record["rows"],tasks,strict=True):
        require(type(r.get("dispatch_wait_ms")) in (int,float) and math.isfinite(r["dispatch_wait_ms"])
                and 0<=r["dispatch_wait_ms"]<=r["e2e_ms"]+.001 and
                (r["first_ms"] is None or r["first_ms"]+.001>=r["dispatch_wait_ms"]) and
                0<=r["e2e_ms"]+j["at_ms"]<=1000*elapsed+1 and
                all(math.isfinite(v) and v>=0 for v in r["stream_gaps_ms"]),"invalid response clock")
        if r["status"]=="invalid_usage":
            require(r.get("transport_complete") is True and r["correct"] is False and
                    not complete_usage(r,reuse,j["body"]["max_tokens"]),"unexplained usage failure")
        if r["status"]=="complete":
            require(r["http"]==200 and r["e2e_ms"]<j["observation_s"]*1000 and type(r["cached_tokens"]) is int and
                    (r["first_ms"] is None and not r["correct"] and not r["stream_gaps_ms"] or
                     r["first_ms"] is not None and r["output_tokens"]>0 and
                     r["first_ms"]+sum(r["stream_gaps_ms"])<=r["e2e_ms"]+.001),"inconsistent stream evidence")
        rows.append(dict(r,credit=int(eligible and r["correct"] and r["e2e_ms"]<=j["budget_ms"])))
    return dict(record,rows=rows,eligible=eligible,credited=sum(r["credit"] for r in rows))


def summarize(phases):
    rows=[r for p in phases for r in p["rows"]]
    def rate(tokens):
        return distribution((sum(r["output_tokens"] for r in p["rows"]) if tokens else
                             sum(r["status"]=="complete" for r in p["rows"]))/p["elapsed_s"]
                            for p in phases if p.get("elapsed_s") and
                            (not tokens or all(r["status"]=="complete" for r in p["rows"])))
    def counts(k):
        return distribution(r.get(k) for r in rows)
    return dict(arrivals=len(rows),correct=sum(r["correct"] for r in rows),credits=sum(r["credit"] for r in rows),
                invalid_usage=sum(r["status"]=="invalid_usage" for r in rows),
                missing=sum(r["status"]=="worker_error" for r in rows),
                rejected=sum(r["status"]=="rejected" for r in rows),
                incomplete=sum(r["status"]!="complete" for r in rows),
                failure_ms=distribution(r.get("e2e_ms") for r in rows if r["status"]!="complete" or not r["correct"]),
                timeout=sum(r["status"]=="TimeoutError" for r in rows),
                late=sum(r.get("e2e_ms",0)>r.get("budget_ms",0) for r in rows),
                eligible=sum(p["eligible"] for p in phases),e2e_ms=counts("e2e_ms"),
                first_ms=counts("first_ms"),dispatch_ms=counts("dispatch_wait_ms"),
                progress_wait_ms=counts("native_queue_ms"),server_queue_ms=counts("server_queue_ms"),
                inter_event_ms=distribution(t for r in rows for t in r.get("stream_gaps_ms",[])),
                tokens_s=rate(True),tasks_s=rate(False),
                credits_s=distribution(p["credited"]/p["elapsed_s"] for p in phases if p.get("elapsed_s")),
                peak_rss=distribution(p.get("peak_rss") for p in phases),host_p99_ms=distribution(p.get("host_ms",{}).get("p99") for p in phases))


def contrast(controls,candidates):
    pairs=list(zip(controls,candidates,strict=True))
    rows=[(x,y) for a,b in pairs for x,y in zip(a["rows"],b["rows"],strict=True)]
    delta=[b["credited"]-a["credited"] for a,b in pairs]
    interval=paired_interval(delta)
    matches={k:sum(x.get(k) is not None and x[k]==y.get(k) for x,y in rows)
             for k in ("input_tokens","cached_tokens","output_tokens","output_hash")}
    lost=sum(x["correct"] and not y["correct"] for x,y in rows)
    late=sum(x["credit"] and not y["credit"] for x,y in rows)
    complete=all(a["eligible"] and b["eligible"] for a,b in pairs) and all(
        x["status"]==y["status"]=="complete" and x["first_ms"] is not None and y["first_ms"] is not None for x,y in rows)
    timing={}
    for key in ("first_ms","e2e_ms"):
        values=[[x[key]-y[key] for x,y in zip(a["rows"],b["rows"])
                 if a["eligible"] and b["eligible"] and x["status"]==y["status"]=="complete"
                 and x["correct"] and y["correct"] and x.get(key) is not None and y.get(key) is not None
                 and all(x[k]==y[k] for k in matches)] for a,b in pairs]
        full=all(len(v)==8 for v in values)
        means=[sum(v)/len(v) for v in values] if full else []
        timing[key]=dict(matched=sum(map(len,values)),mean=sum(means)/len(means) if full else None,
                         paired_95=paired_interval(means))
    return dict(delta=delta,paired_95=interval,complete=complete,matched=matches,mean_time_saved_ms=timing,
                lost_correct=lost,lost_credit=late,gained_credit=sum(y["credit"] and not x["credit"] for x,y in rows),
                passed=bool(complete and not lost and not late and interval[0]>0 and
                            all(n==len(rows) for n in matches.values())))


def capacity(observations):
    """Require all three CPU memory censuses on a successful worker."""
    if not isinstance(observations,list) or len(observations)!=3:
        return False
    amounts=("model_bytes","compute_bytes","context_bytes","auxiliary_bytes")
    for m in observations:
        if (not isinstance(m,dict) or not all(type(m.get(k)) is int and m[k]==1
                for k in ("group_capacity","group_places"))
                or not isinstance(m.get("stores"),list) or len(m["stores"])!=1):
            return False
        host=m["stores"][0]
        if (not isinstance(host,dict) or host.get("kind")!="host"
                or not all(type(host.get(k)) is int and host[k]>=0 for k in (*amounts,"headroom","charged"))
                or host["model_bytes"]==0 or host["charged"]!=sum(host[k] for k in amounts)
                or "proven_reclaimable" not in host or host["proven_reclaimable"] is not None):
            return False
    return True


def trial_eligible(item):
    trial=item["trial"]
    ok=not trial.get("failure") and valid(item["coverage"]) and capacity(trial.get("memory"))
    if not trial.get("failure"):
        require(0<trial["startup_s"]<=trial["cost_s"]<=item["coverage"]["elapsed_s"]
                and sum(p["elapsed_s"] for p in trial["phases"])
                +trial["startup_s"]<=trial["cost_s"]+.001,"impossible launch clock")
    return ok


def review(records):
    require(len(records)==6+7*len(ORDERS) and records[-1]=={"verified_end":True},"incomplete schedule")
    cfg=records[0]["configuration"]
    bins=cfg["binaries"]
    require(all(cfg[k]==v for k,v in SPEC.items()) and records[0]["id"]==identity(cfg)
            and re.fullmatch("[a-f0-9]{40}",cfg["revision"]) and cfg["hardware"]!="unknown"
            and type(cfg["cpu_count"]) is int and cfg["cpu_count"]>0
            and bins==BINARIES,"changed settings or worker")
    original=records[1]["calibrated"]
    require(records[1]["seconds"]>0 and original["count"]>0 and original["bytes"]>0
            and re.fullmatch("[a-f0-9]{64}",original["sha256"]),"missing preparation")
    integrity(records[2:5])
    same_refs=len({identity(r["expected"]) for t in records[2:5] for r in t["check"]["results"]})==1
    history={(mode,reuse,label):[] for mode in MODES for reuse in (False,True) for label in PHASES}
    totals={k:[] for k in MODES}
    used=previous()
    for i in range(len(ORDERS)):
        offset=5+i*7
        entry=records[offset]
        seed=entry["seed"]
        require(seed not in used and entry==draw(i,seed) and
                len({h for group in entry["wire"] for h in group})==16,"changed or repeated draw")
        used.add(seed)
        for j,(reuse,mode) in enumerate(schedule(i)):
            item=records[offset+1+j]
            trial=item["trial"]
            tasks=workload(seed,reuse)
            require(item["reuse"] is reuse and item["mode"]==mode and item["before"]==original and
                    trial["index"]==i and trial["stage"]=="sampling" and trial["name"]==arm(mode).name and
                    trial["settings"]==dataclasses.asdict(arm(mode)) and trial["workload_id"]==identity(tasks)
                    and [p["phase"] for p in trial["phases"]]==list(PHASES),"changed pair or order")
            ok=trial_eligible(item)
            totals[mode].append(item)
            for phase in trial["phases"]:
                history[mode,reuse,phase["phase"]].append(score_phase(phase,tasks,reuse,ok))
    costs={}
    for mode,runs in totals.items():
        costs[mode]=dict(startup_s=distribution(x["trial"]["startup_s"] for x in runs),
                         total_s=sum(x["trial"]["cost_s"] for x in runs),
                         peak_rss=distribution(x["coverage"]["peak_rss"] for x in runs),
                         host_p99_ms=distribution(x["coverage"]["host_ms"]["p99"] for x in runs),
                         trials=len(runs),failures=sum(bool(x["trial"]["failure"]) for x in runs),
                         unchanged=sum(x["after"]==original for x in runs))
    comparisons={}
    for reuse in (False,True):
        for label in PHASES:
            runs={m:history[m,reuse,label] for m in MODES}
            results={m:summarize(phases) for m,phases in runs.items()}
            changes={b+"-"+a:contrast(runs[a],runs[b]) for a,b in itertools.combinations(MODES,2)}
            comparisons[("reuse-" if reuse else "disabled-")+label]=dict(metrics=results,changes=changes)
    require(sum(s["arrivals"] for group in comparisons.values() for s in group["metrics"].values())==PLANNED,
            "lost arrivals")
    gate=all(record["passed"] for group in comparisons.values() for name,record in group["changes"].items()
             if name.startswith("reflow-"))
    return dict(hardware=cfg["hardware"],revision=cfg["revision"],planned=PLANNED,
                calibration_s=records[1]["seconds"],control_s=sum(r["seconds"] for r in records[2:5]),
                costs=costs,comparisons=comparisons,matched_references=same_refs,passed=gate and same_refs,measured_vram=None,tuning_payback=None)


def compare(sets):
    require(len(sets)==2,"two jobs required")
    require(sets[0][0]["configuration"]["binaries"]==sets[1][0]["configuration"]["binaries"],
            "different executables across hosts")
    results=[review(ledger) for ledger in sets]
    draws=[r for ledger in sets for r in ledger if "draw" in r]
    require(len({d["seed"] for d in draws})==12 and len({r["revision"] for r in results})==1
            and len({h for d in draws for group in d["wire"] for h in group})==12*16,
            "unmatched revision or repeated request")
    return dict(planned=2*PLANNED,passed=all(r["passed"] for r in results),gpu_measured=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",nargs="+",type=Path)
    p.add_argument("--home",type=Path)
    opts=p.parse_args()
    if opts.home:
        require(len(opts.ledger)==1,"one experiment per job")
        experiment(opts.home.resolve(),opts.ledger[0])
    sets=[read(p) for p in opts.ledger]
    report=review(sets[0]) if len(sets)==1 else compare(sets)
    print(json.dumps(report,indent=2,sort_keys=True))
    if opts.home and any(s["incomplete"] for g in report["comparisons"].values() for s in g["metrics"].values()):
        raise SystemExit("incomplete measurements")
