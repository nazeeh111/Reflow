"""Prospective one-permit CPU comparison. No production scheduling change."""
from __future__ import annotations

import argparse
import asyncio
from contextvars import ContextVar
from dataclasses import asdict
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import time

from reflow.models import digest, Library, private_dir
from reflow.server import DeadlineGate, Gateway, MAX_HEADER
from tools.live import cpu_name, get, server
from tools.offline_codex import isolation
from . import sampling as s
from .backlog import choose, POLICIES
from .direct_integrity import check_direct
from .frozen import copy_snapshot, snapshot
from .measure import distribution, identity, Pulse
from .memory import snapshot as memory
from .audit import require
from .paired import phase
from .repeat_calls import covered, exact_interval
from .slots import WORKER, sample

ORDERS=tuple(itertools.permutations(POLICIES))
ARM=s.arm("reflow")
SPEC=dict(s.LIMITS,study="backlog",engine=s.ENGINE_SHA,worker=s.REFLOW,device="cpu",model=s.MODEL,
          weights=s.WEIGHTS,context=s.CONTEXT,slots=1,prefill=256,queue=8,permits=1,reuse=False,
          planned=288,orders=[list(x) for x in ORDERS],tuning=s.DIRECT_TUNING_SECONDS,filesystem="uncontrolled",
          network="Linux loopback only",vram=None)
STAMP=ContextVar("request-start")


def workload(seed):
    require(type(seed) is int and 0<=seed<2**63,"invalid seed")
    rng=random.Random(seed)
    tasks=s.workload(seed,False)
    for wave in (0,1):
        times=rng.sample(range(0,80,20),4)
        for j in tasks[wave*4:wave*4+4]:
            j.update(send_target=True,at_ms=j["at_ms"]+times.pop())
            msg=j["body"]["messages"][0]
            msg["content"]=msg["content"].replace("Capacity check ","Backlog study ",1)
    return tasks


def wire(job):
    return hashlib.sha256(json.dumps(job["body"]).encode()).hexdigest()


def draw(i,seed):
    tasks=workload(seed)
    return dict(draw=i,seed=seed,wire=[wire(j) for j in tasks],workload=identity(tasks))


class TrialGate(DeadlineGate):
    """Keep original ticket cancellation semantics. Record selection for offline replay."""
    def __init__(self,policy):
        super().__init__(1)
        self.policy=policy
        self.owed=False
        self.records=[]
        self.current=None
        self.origin=time.monotonic()

    async def acquire(self,target):
        body,start=STAMP.get()
        row=dict(wire=body,start=start-self.origin,target=target-self.origin,queued=time.monotonic()-self.origin)
        self.records.append(row)
        if self.free:
            row["selected"]=row["queued"]
            self.current=row
        await super().acquire((target,row))
        row["grant"]=time.monotonic()-self.origin

    def release(self):
        now=time.monotonic()
        self.current["released"]=now-self.origin
        self.current=None
        tickets=[t for t in self.waiting if not t.done()]
        if tickets:
            i=choose(self.policy,[self.waiting[t][0] for t in tickets],now,self.owed)
            self.owed=self.policy=="defer" and i>0
            ticket=tickets[i]
            _,self.current=self.waiting.pop(ticket)
            self.current["selected"]=now-self.origin
            ticket.set_result(None)
        else:
            self.owed=False
            self.free+=1


class MeasuredGateway(Gateway):
    async def forward(self,writer,method,path,body,start,sent,progress,deadline):
        token=STAMP.set((hashlib.sha256(body).hexdigest(),start))
        try:
            return await super().forward(writer,method,path,body,start,sent,progress,deadline)
        finally:
            STAMP.reset(token)


async def burst(state,order,tasks,trial):
    port,key,pid,_=state
    client=secrets.token_hex(32)
    app=MeasuredGateway(s.MODEL,"magnitude",client,key,port,1,queue=8,queue_order="deadline")
    app.gate=TrialGate(order)
    async with await asyncio.start_server(app.handle,"127.0.0.1",0,limit=MAX_HEADER) as listener:
        public=listener.sockets[0].getsockname()[1]
        for label in s.PHASES:
            before=vars(app.counters).copy()
            app.gate.origin=time.perf_counter()
            rec=await asyncio.to_thread(phase,label,tasks,pid,public,client,app.gate.origin,rss_factory=sample)
            for _ in range(100):
                if not app.connections:
                    break
                await asyncio.sleep(.01)
            delta={k:v-before[k] for k,v in vars(app.counters).items()}
            rec.update(queue_trace=app.gate.records,counter_delta=delta,free=app.gate.free,
                       drained=not app.connections and not app.gate.waiting and app.gate.current is None)
            trial["phases"].append(s.account_usage(rec,tasks,False))
            require(rec["drained"] and app.gate.free==1,"unfinished live request")
            app.gate.records=[]
            trial["memory"].append(await asyncio.to_thread(memory,get,port,key))


def trial(home,order,i,tasks,cache,original):
    started=time.perf_counter()
    data=dict(stage="backlog",index=i,settings=asdict(ARM),name=ARM.name,workload_id=identity(tasks),
              memory=[],phases=[],failure=None,startup_s=None)
    with s.TreeRSS(os.getpid()) as tree,Pulse() as timer:
        try:
            with server(home,s.MODEL,"reflow",s.CONTEXT,1,tuning=SPEC["tuning"],exact_cache=cache) as state:
                data["startup_s"]=state[-1]
                data["memory"].append(memory(get,*state[:2]))
                asyncio.run(burst(state,order,tasks,data))
        except Exception as exc:
            data["failure"]=type(exc).__name__
            for label in s.PHASES[len(data["phases"]):]:
                data["phases"].append(dict(phase=label,eligible=False,credited=0,failed=8,arrivals=8,
                    rows=[dict(id=j["id"],correct=False,status="worker_error",budget_ms=j["budget_ms"],
                               abort_ms=(time.perf_counter()-started)*1000) for j in tasks]))
        data["cost_s"]=time.perf_counter()-started
    coverage=dict(tree.coverage(),elapsed_s=time.perf_counter()-started,host_ms=distribution(timer.delay),
                  peak_rss=max((v for _,v in tree.values),default=0))
    return dict(trial=data,order=order,coverage=coverage,before=original,after=snapshot(cache))


def run(home,output):
    def verified():
        return (isolation() and os.geteuid()!=0 and Library(home).load(s.MODEL)["sha256"]==s.WEIGHTS
                and digest(WORKER)==s.REFLOW)
    require(verified(),"incorrect preparation")
    root=home/"backlog"
    root.mkdir(mode=0o700)
    base=private_dir(root/"base")
    cfg=dict(SPEC,revision=os.environ["REFLOW_REVISION"],hardware=cpu_name(),cpu_count=os.cpu_count())
    with output.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        start=time.perf_counter()
        with server(home,s.MODEL,"reflow",s.CONTEXT,1,tuning=SPEC["tuning"],exact_cache=base):
            pass
        original=snapshot(base)
        emit(dict(calibrated=original,seconds=time.perf_counter()-start))
        order=itertools.count()
        def copy():
            return copy_snapshot(base,root/f"trial-{next(order)}",original)
        start=time.perf_counter()
        check=check_direct(home,s.MODEL,ARM,s.CONTEXT,cache_factory=copy)
        emit(dict(integrity="reflow",seconds=time.perf_counter()-start,check=check))
        require(check["passed"],"interruption control failed")
        seen=set()
        for i,policies in enumerate(ORDERS):
            for _ in range(1000):
                entry=draw(i,secrets.randbits(63))
                if len(set(entry["wire"]))==8 and not seen.intersection(entry["wire"]):
                    break
            else:
                raise ValueError("unable to draw new inputs")
            seen.update(entry["wire"])
            emit(entry)
            for policy in policies:
                emit(trial(home,policy,i,workload(entry["seed"]),copy(),original))
        emit(dict(verified_end=verified() and snapshot(base)==original))


def queue_review(p,tasks,policy):
    """Verify against gate events. Do not infer admission order from response lengths."""
    if not p.get("drained") or p.get("free")!=1 or any(r["status"]!="complete" for r in p["rows"]):
        return None
    trace=p["queue_trace"]
    if len(trace)!=8 or any(set(e)!={"start","wire","target","queued","selected","grant","released"} for e in trace):
        return None
    table={wire(job):(job,row) for job,row in zip(tasks,p["rows"],strict=True)}
    require(len(table)==8 and {r["wire"] for r in trace}==set(table),"different request at admission")
    if (set(p["counter_delta"])!={"active","queued","rejected","cancelled","responses_started","responses_completed"}
            or any(p["counter_delta"].values())):
        return None
    max_offset=0.0
    for event in trace:
        job,r=table[event["wire"]]
        a=job["at_ms"]
        start=event["start"]
        opened,granted=event["queued"],event["grant"]
        delay=r["dispatch_wait_ms"]
        wait=r["server_queue_ms"]
        target=max(1,int(job["budget_ms"]-delay))
        max_offset=max(max_offset,opened*1000-a)
        ttft=r["timings"]["time_to_first_token_ms"]
        service=r["timings"]["prompt_ms"]+r["timings"]["predicted_ms"]
        require(granted*1000+ttft<=a+r["first_ms"]+.01
                and granted*1000+service<=a+r["e2e_ms"]+.01,"worker time outside permit")
        require(all(type(x) in (float,int) and math.isfinite(x) for x in
                    (start,opened,granted,wait,event["selected"],event["released"],event["target"]))
                and 0<=start<=opened<=event["selected"]<=granted<=event["released"]
                and event["released"]<=p["elapsed_s"]+1.1 and start*1000+.01>=a
                and (a+delay)<=start*1000+10 and granted*1000<=a+r["progress"][0][0]+.01
                and 0<=wait<=r["e2e_ms"] and -.002<=wait-(granted-start)*1000<=5
                and r["target_ms"]==target and abs((event["target"]-start)*1000-target)<.001,
                "unmatched admission time or target")
    require(trace==sorted(trace,key=lambda e:e["queued"]),"out-of-order arrival log")
    left=trace[:]
    last=0.
    owed=False
    order=[]
    jumps=[]
    while left:
        when=max(last,left[0]["queued"])
        available=[r for r in left if r["queued"]<=when]
        which=choose(policy,[r["target"] for r in available],when,owed)
        job=left.pop(which)
        require(job["selected"]==when,"changed queue discipline")
        owed=policy=="defer" and which!=0
        if which:
            jumps.append(len(order))
        order.append(table[job["wire"]][0]["id"])
        last=job["released"]
    incoming=[table[r["wire"]][0]["id"] for r in trace]
    expected=[t["id"] for t in sorted(tasks,key=lambda j:j["at_ms"])]
    return dict(issued=order,arrived=incoming,in_order=expected==incoming,overtakes=jumps,
                max_arrival_delay_ms=max_offset)


def monitor(data):
    return bool(data.get("elapsed_s") and s.valid(data) and covered(data["host_ms"],data["elapsed_s"]))


def attributable(control,candidate):
    """Sensitivity test. Never credit an improvement without an earlier grant."""
    changes=[]
    preserved=0
    bypasses=0
    skews=[]
    for a,b in zip(control,candidate,strict=True):
        seen=a["eligible"] and b["eligible"]
        old,new=a.get("queue"),b.get("queue")
        first=8
        margin=math.inf
        if seen and old and new:
            different=next((i for i,pair in enumerate(zip(old["issued"],new["issued"]))
                            if pair[0]!=pair[1]),8)
            first=max(different,min(new["overtakes"],default=8))
            bypasses+=len(new["overtakes"])
            # Both arms could move toward the threshold. Require both outcomes
            # to survive the largest phase-wide arrival discrepancy plus 1 ms.
            margin=1.+max([abs(x["dispatch_wait_ms"]-y["dispatch_wait_ms"])
                           for x,y in zip(a["rows"],b["rows"],strict=True)]+
                          [1000*abs(x[k]-y[k]) for x,y in zip(a["queue_trace"],b["queue_trace"],strict=True)
                           for k in ("start","queued","target")])
            skews.append(margin)
        effect=0
        for x,y in zip(a["rows"],b["rows"],strict=True):
            if x["credit"] and not y["credit"]:
                effect-=1
            if not x["credit"] and y["credit"] and first<8 and x["correct"] and y["correct"]:
                j=y["id"]
                if (first<=new["issued"].index(j)<old["issued"].index(j)
                        and y["e2e_ms"]+margin<=y["budget_ms"] and x["e2e_ms"]-margin>x["budget_ms"]):
                    preserved+=1
                    effect+=1
        changes.append(effect)
    sampled=s.paired_interval(changes)
    exact=exact_interval(changes)
    return dict(delta=changes,robust_gains=preserved,bypasses=bypasses,margin_ms=distribution(skews),
                paired_95=sampled,paired_97_5=exact,passed=bool(bypasses and sampled[0]>0 and exact[0]>0))


def grade(data):
    require(len(data)==28 and data[-1]=={"verified_end":True},"incomplete schedule")
    cfg=data[0]["configuration"]
    require(data[0]["id"]==identity(cfg) and all(cfg[k]==v for k,v in SPEC.items())
            and re.fullmatch("[a-f0-9]{40}",cfg["revision"]) and cfg["hardware"]!="unknown"
            and cfg["cpu_count"]==4,"wrong study profile")
    from .prefill import digest_valid
    initial=data[1]["calibrated"]
    require(data[1]["seconds"]>0 and digest_valid(initial),"no common snapshot")
    s.integrity([data[2]],configs=(ARM,))
    history={order:{label:[] for label in s.PHASES} for order in POLICIES}
    launches={name:[] for name in POLICIES}
    seen=set()
    for i,order in enumerate(ORDERS):
        index=3+4*i
        entry=data[index]
        seed=entry["seed"]
        require(entry==draw(i,seed) and len(set(entry["wire"]))==8 and not seen.intersection(entry["wire"]),
                "repeated input, changed request or changed arrival")
        seen.update(entry["wire"])
        tasks=workload(seed)
        for name,item in zip(order,data[index+1:index+4],strict=True):
            t=item["trial"]
            require(t["workload_id"]==entry["workload"] and t["settings"]==asdict(ARM)
                    and t["stage"]=="backlog" and t["name"]==ARM.name and i==t["index"]
                    and item["order"]==name and item["before"]==initial and digest_valid(item["after"]),
                    "unmatched workload, worker or launch")
            valid=s.trial_eligible(item) and monitor(item["coverage"])
            launches[name].append(item)
            for label,p in zip(s.PHASES,t["phases"],strict=True):
                require(p["phase"]==label,"phase mismatch")
                order_check=queue_review(p,tasks,name)
                ok=valid and monitor(p) and bool(order_check and order_check["in_order"]
                                             and order_check["max_arrival_delay_ms"]<=50)
                scores=s.score_phase(p,tasks,False,ok)
                history[name][label].append(dict(scores,queue=order_check))
    metrics={}
    for name,phases in history.items():
        records=launches[name]
        metrics[name]=dict(total_s=sum(x["trial"]["cost_s"] for x in records),
                           startup_s=distribution(x["trial"]["startup_s"] for x in records),
                           peak_tree_rss=max(x["coverage"]["peak_rss"] for x in records),
                           tree_wake_ms=distribution(x["coverage"]["host_ms"]["p99"] for x in records),
                           failures=sum(bool(x["trial"]["failure"]) for x in records))
        for label,runs in phases.items():
            metrics[name][label]=dict(s.summarize(runs),schedules=[r["queue"] for r in runs],
                tardiness_ms=distribution(max(0,row["e2e_ms"]-row["budget_ms"])
                    for run in runs for row in run["rows"] if "e2e_ms" in row))
    effects={}
    for left,right in itertools.combinations(POLICIES,2):
        reports=effects[left+"_to_"+right]={}
        for label in s.PHASES:
            delta=s.contrast(history[left][label],history[right][label])
            bounds=exact_interval(delta["delta"])
            robust=attributable(history[left][label],history[right][label]) if right=="defer" else None
            reports[label]=dict(delta,paired_97_5=bounds,order_check=robust,
                                passed=delta["passed"] and bounds[0]>0 and (robust is None or robust["passed"]))
    return dict(hardware=cfg["hardware"],revision=cfg["revision"],metrics=metrics,effects=effects,
                calibration_s=data[1]["seconds"],integrity_s=data[2]["seconds"],planned=288,
                serving_gain=False,gpu_measured=False,payback=None)


def compare(sets):
    require(len(sets)==2,"both planned jobs required")
    reports=list(map(grade,sets))
    require(len({r["revision"] for r in reports})==1
            and len({entry["seed"] for data in sets for entry in data if "draw" in entry})==12
            and len({key for data in sets for entry in data if "draw" in entry for key in entry["wire"]})==96,
            "unmatched study")
    refs={identity(row["expected"]) for data in sets for row in data[2]["check"]["results"]}
    passed=len(refs)==1 and all(v["passed"] for report in reports for k,vv in report["effects"].items()
                                if k.endswith("_to_defer") for v in vv.values())
    return dict(planned=576,reference_signatures=len(refs),eligible_for_review=passed,
                serving_gain=False,gpu_measured=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--home",type=Path)
    args=p.parse_args()
    if args.home:
        require(len(args.ledger)==1,"single output required")
        run(args.home.resolve(),args.ledger[0])
    data=list(map(s.read,args.ledger))
    report=grade(data[0]) if len(data)==1 else compare(data)
    print(json.dumps(report,sort_keys=True,indent=2,allow_nan=False))
    if args.home and any(v[label]["incomplete"] for v in report["metrics"].values() for label in s.PHASES):
        raise SystemExit("incomplete queue trial")
