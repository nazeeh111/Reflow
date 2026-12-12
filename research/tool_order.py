"""Paired, disconnected worker choice check. See TOOL_ORDER.md for the design."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import asdict
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import time

from reflow.client import post, status_at
from reflow.engine import executable
from reflow.models import Library, digest
from reflow.plan import Workload
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .codex_pairs import TreeRSS, limits, MEMORY
from .measure import distribution, identity, paired_interval, Pulse
from .paired import MAX_DELAY, MAX_SAMPLE_GAP
from .protocols import decode, payload, PATHS, require

MODEL = "qwen35-08b"
WEIGHTS = "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517"
WORK = Workload(4096, 1)
ENGINES = ("magnitude", "llama")
PASSES = ("first", "repeat")
BUDGET = 60
ROUNDS = 6
PLAN = dict(model=MODEL, weights=WEIGHTS, workload=asdict(WORK), device="cpu",
            budget_s=BUDGET, rounds=ROUNDS, output_cap=128, temperature=0,
            max_rss=MEMORY, host_ms=MAX_DELAY, max_gap_s=MAX_SAMPLE_GAP)
CLOCK = time.monotonic


def requests(seed):
    rng = random.Random(seed)
    a,b,c,d,e,f = rng.sample(range(10,100),6)
    cases = (
        ([a], f"Call lookup once with n={a}."),
        ([b,c], f"Call lookup twice in order, first n={b} then n={c}."),
        ([d,e,f], f"Call lookup three times in order, first n={d}, then n={e}, then n={f}."),
    )
    work = []
    for protocol in PATHS:
        for expected, prompt in cases:
            for choice in ("mandatory","automatic"):
                body = payload(protocol,MODEL,prompt,"tools",PLAN["output_cap"])
                if choice == "automatic":
                    del body["tool_choice"]
                work.append((protocol,choice,expected,body))
    rng.shuffle(work)
    return work


def wire(job):
    return hashlib.sha256(json.dumps(job[-1],ensure_ascii=False).encode()).hexdigest()


def public_calls(answer):
    """Retain exact lookup integers, argument validity and call identity without model prose."""
    calls = []
    for item in answer["calls"]:
        cid, args = item["id"], item["arguments"]
        number = args["n"] if (isinstance(args,dict) and set(args)=={"n"}
                               and type(args["n"]) is int) else None
        calls.append(dict(id_hash=identity(cid) if isinstance(cid,str) and cid.strip() else None,
                          lookup=item["name"]=="lookup", n=number))
    return calls


def exact(calls, expected):
    return (len(calls)==len(expected) and len({c["id_hash"] for c in calls})==len(calls)
            and all(isinstance(c["id_hash"],str) and re.fullmatch("[0-9a-f]{64}",c["id_hash"])
                    and c["lookup"] is True and type(c["n"]) is int and c["n"]==n
                    for c,n in zip(calls,expected)))


def observe(port, key, job):
    protocol, choice, expected, body = job
    row = dict(wire=wire(job), status="error", calls=[], http_status=None, queue_ms=None)
    start = CLOCK()
    try:
        with closing(post(port,key,PATHS[protocol],body,timeout=BUDGET,observation=row)) as events:
            result = decode(events,protocol)
        row.update(status="complete", calls=public_calls(result))
    except Exception as exc:
        row["status"] = "rejected" if row["http_status"] not in (None,200) else type(exc).__name__
    return dict(row, elapsed_s=CLOCK()-start)


def verify_service(state, cfg, worker):
    require(state["engine"]==worker and state["model"]==MODEL and state["sha256"]==WEIGHTS
            and state["worker_sha256"]==cfg["binaries"][worker] and state["device"]=="cpu"
            and state["workload"]==PLAN["workload"] and state["session"], "unexpected service")


def trial(home, worker, index, jobs, config):
    phases = []
    error = boot = None
    try:
        with server(home,MODEL,"product",WORK.context,1,portable=worker=="llama") as (port,key,pid,boot):
            state = status_at(port,key)
            verify_service(state,config,worker)
            for label in PASSES:
                current = dict(phase=label,rows=[],reading=None,stable=False)
                phases.append(current)
                meter = TreeRSS(os.getpid())
                meter.worker = pid
                with meter as rss, Pulse() as pulse:
                    for item in jobs:
                        current["rows"].append(observe(port,key,item))
                current["reading"] = dict(**rss.coverage(),rss=max((v for _,v in rss.values),default=0),
                                          host=distribution(pulse.delay))
                end = status_at(port,key)
                verify_service(end,config,worker)
                require(end["session"]==state["session"] and isolation(),"service changed")
                current["stable"] = True
    except Exception as exc:
        error = type(exc).__name__
    for label in PASSES[len(phases):]:
        phases.append(dict(phase=label,rows=[],reading=None,stable=False))
    for phase in phases:
        for item in jobs[len(phase["rows"]):]:
            phase["rows"].append(dict(wire=wire(item),status="unavailable",calls=[],
                                      http_status=None,queue_ms=None,elapsed_s=None))
    return dict(worker=worker, index=index, error=error, boot_s=boot, phases=phases)


def run(home, path):
    require(isolation(),"requires isolated loopback")
    def binaries():
        return {e:digest(executable(e)) for e in ENGINES}
    require(Library(home).load(MODEL)["sha256"]==WEIGHTS,"incorrect model")
    config = dict(PLAN, binaries=binaries(), revision=os.environ["REFLOW_REVISION"], host=cpu_name(),
                  cpus=os.cpu_count(), network="Linux loopback only")
    seen = set()
    with path.open("x",encoding="ascii",newline="\n") as f:
        def emit(item):
            print(json.dumps(item,sort_keys=True,allow_nan=False,separators=(",",":")),file=f,flush=True)
        emit(dict(configuration=config,id=identity(config)))
        os.fsync(f.fileno())
        for i in range(ROUNDS):
            while True:
                seed = secrets.randbits(63)
                jobs = requests(seed)
                hashes = {wire(j) for j in jobs}
                if len(hashes)==18 and seen.isdisjoint(hashes):
                    seen.update(hashes)
                    break
            emit(dict(draw=i,seed=seed))
            for worker in ENGINES if i%2==0 else ENGINES[::-1]:
                emit(trial(home,worker,i,jobs,config))
        emit(dict(verified_end=bool(isolation() and binaries()==config["binaries"]
                                    and Library(home).load(MODEL)["sha256"]==WEIGHTS)))


def valid(row, job):
    require(row["wire"]==wire(job),"request mismatch")
    if row["status"]=="unavailable":
        require(row["elapsed_s"] is None and not row["calls"] and row["http_status"] is None
                and row["queue_ms"] is None,"unavailable request has a result")
        return False
    require(math.isfinite(row["elapsed_s"]) and row["elapsed_s"]>0,"invalid duration")
    if row["status"]!="complete":
        require(not row["calls"],"calls without complete stream")
        return False
    require(row["http_status"]==200 and row["queue_ms"] is not None
            and 0<=row["queue_ms"]<=1000*row["elapsed_s"]+.001, "missing response or queue time")
    return exact(row["calls"],job[2])


def analyze(data):
    require(len(data)==2+3*ROUNDS and data[-1]=={"verified_end":True},"unverified ledger")
    cfg = data[0]["configuration"]
    require(data[0]["id"]==identity(cfg) and all(cfg[k]==v for k,v in PLAN.items())
            and cfg["network"]=="Linux loopback only" and re.fullmatch("[0-9a-f]{40}",cfg["revision"])
            and set(cfg["binaries"])==set(ENGINES) and len(set(cfg["binaries"].values()))==2
            and all(re.fullmatch("[0-9a-f]{64}",v) for v in cfg["binaries"].values()),"settings drift")
    seen = set()
    scores = defaultdict(Counter)
    pairs = defaultdict(list)
    accounting = {}
    for i in range(ROUNDS):
        draw = data[3*i+1]
        jobs = requests(draw["seed"])
        ids = {wire(j) for j in jobs}
        require(draw["draw"]==i and len(ids)==18 and seen.isdisjoint(ids),"incomplete or repeated draw")
        seen.update(ids)
        for j,engine in enumerate(ENGINES if i%2==0 else ENGINES[::-1]):
            trial = data[3*i+2+j]
            require(trial["index"]==i and trial["worker"]==engine and len(trial["phases"])==2,
                    "arm order drift")
            a = accounting.setdefault(engine,dict(offers=0,correct=0,credit=0,invalid_passes=0,
                                                 not_completed=0,late=0,rejected=0,unavailable=0,
                                                 queue_ms=[],elapsed_s=[],rss=[],host_p99_ms=[],boot_s=[]))
            a["boot_s"].append(trial["boot_s"])
            for label,phase in zip(PASSES,trial["phases"]):
                require(phase["phase"]==label and len(phase["rows"])==18,"incomplete pass")
                read = phase["reading"]
                qualified = bool(trial["error"] is None and phase["stable"] and read and limits(read))
                a["invalid_passes"] += int(not qualified)
                if read:
                    a["rss"].append(read["rss"])
                    a["host_p99_ms"].append(read["host"]["p99"])
                for job,row in zip(jobs,phase["rows"]):
                    protocol,choice,expected,_ = job
                    correct = valid(row,job)
                    late = row["elapsed_s"] is not None and row["elapsed_s"]>BUDGET
                    credit = qualified and correct and not late
                    a["offers"]+=1
                    a["not_completed"]+=int(row["status"]!="complete")
                    a["rejected"]+=int(row["status"]=="rejected")
                    a["unavailable"]+=int(row["status"]=="unavailable")
                    a["late"]+=int(late)
                    a["correct"]+=int(correct)
                    a["credit"]+=int(credit)
                    for k in ("queue_ms","elapsed_s"):
                        a[k].append(row[k])
                    scores[engine,label,choice,len(expected)][protocol]+=int(credit)
                    pairs[label,choice,len(expected),i,protocol].append((engine,correct,credit))
    for a in accounting.values():
        for k in list(a):
            if isinstance(a[k],list):
                a[k]=distribution(a[k])
    comparisons = {}
    clean = all(not a["invalid_passes"] and not a["not_completed"] for a in accounting.values())
    for label in PASSES:
        for choice in ("mandatory","automatic"):
            for arity in (1,2,3):
                changes = []
                gained = lost = lost_valid = 0
                for i in range(ROUNDS):
                    delta = 0
                    for protocol in PATHS:
                        x,y = sorted(pairs[label,choice,arity,i,protocol],key=lambda row:ENGINES.index(row[0]))
                        delta+=int(y[2])-int(x[2])
                        gained+=int(y[2] and not x[2])
                        lost+=int(x[2] and not y[2])
                        lost_valid+=int(x[1] and not y[1])
                    changes.append(delta)
                comparisons[f"{label}-{choice}-{arity}"] = dict(
                    **{engine:dict(scores[engine,label,choice,arity]) for engine in ENGINES},
                    gained=gained,lost=lost,lost_correct=lost_valid,deltas=changes,
                    paired_95=paired_interval(changes))
    primary = [comparisons[f"{k}-mandatory-2"] for k in PASSES]
    return dict(accounting=accounting,groups=comparisons,complete=clean,
                qualifies_in_this_job=clean and all(r["paired_95"][0]>0 and not r["lost_correct"]
                                                   for r in primary), serving_gain=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home",type=Path)
    parser.add_argument("--output",type=Path,required=True,help="read existing ledger unless --home is set")
    args=parser.parse_args()
    if args.home:
        run(args.home.resolve(),args.output)
    result=analyze(list(map(json.loads,args.output.read_bytes().splitlines())))
    print(json.dumps(result,indent=2,sort_keys=True))
    if not result["complete"]:
        raise SystemExit(1)
