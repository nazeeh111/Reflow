"""Held-out prompt comparison on the installed Apple Silicon and Windows workers."""
from __future__ import annotations

import argparse
from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import random
import re
import secrets
import sys
import threading
import time

from reflow.client import post, status_at, strict_json
from reflow.protocols import decode, PATHS, require
from reflow.server import route
from .measure import identity, Pulse, paired_interval, distribution, file_hash
from . import package_calls as pilot

WORKERS = {
    "darwin":"104b7a79bd202573a1b48a1a6d0c39ea2f939ab941a8773a877b3328807451b1",
    "win32":"0b8dd11ccb559c30306d98c77e1970d9815b7017b6ebec4794578beac2875e6a",
}
POLICIES = ("isolated","order")
ROUNDS = 6
SPEC = dict(build=pilot.BUILD, model=pilot.MODEL, weights=pilot.WEIGHTS, context=4096, slots=1,
            prefill=256,temperature=0,max_tokens=128,budget_s=60,rounds=ROUNDS,
            warmup="after readiness", instruction=pilot.INSTRUCTIONS["order"],
            max_rss=3<<30,max_gap_s=.5,max_wake_ms=50)


def cases(seed,panel):
    require(type(seed) is int and 0<=seed<2**63 and panel in ("a","b"),"invalid draw")
    rng=random.Random(seed)
    small=[(a,b) for a in range(1,10) for b in range(1,10)
           if a!=b and (a,b)!=(4,7) and (a<=4)==(panel=="a")]
    short=rng.sample(small,ROUNDS)
    start=10 if panel=="a" else 55
    values=rng.sample(range(start,start+45),6*ROUNDS)
    for i in range(ROUNDS):
        one,x,y,j,k,m=values[i*6:i*6+6]
        a,b=short[i]
        tasks=[
            ("lookup",[a,b],f"Call lookup twice in order, first n={a} then n={b}."),
            ("fetch_entry",[x,y],f"Call fetch_entry twice in order, first n={x} then n={y}."),
            ("read_number",[one],f"Call read_number once with n={one}."),
            ("lookup",[j,k,m],f"Call lookup three times in order, first n={j}, then n={k}, then n={m}.")]
        yield from paired_jobs(tasks,panel,i,rng,ROUNDS,POLICIES)


def paired_jobs(tasks,panel,i,rng,rounds,policies):
    jobs=[(api,*case) for api in PATHS for case in tasks]
    rng.shuffle(jobs)
    phase="before" if i<rounds//2 else "after"
    for pair,(api,name,ns,question) in enumerate(jobs):
        for variant in policies[::(-1 if (i+pair)%2 else 1)]:
            request=pilot.body(api,variant,phase,question)
            request["cache_salt"]=f"panel-{panel}-{i}-{pair}-{variant}"
            tool=request["tools"][0]
            tool.get("function",tool)["name"]=name
            if api=="messages":
                request["tool_choice"]["name"]=name
            yield dict(phase=phase,api=api,variant=variant,round=i,pair=pair,
                       function=name,expected=ns,request_id=identity(request)),request


def ask(port,key,case,body,*,direct=False):
    path=PATHS[case["api"]]
    if direct:
        path=route(path,"magnitude")
    r=dict(case,calls=[],http_status=None,queue_ms=None,error=None)
    start=time.monotonic()
    try:
        with closing(post(port,key,path,body,timeout=SPEC["budget_s"],observation=r)) as events:
            result=decode(events,case["api"])
        for call in result["calls"]:
            args=call["arguments"]
            param=case.get("parameter","n")
            n=args[param] if set(args)=={param} and type(args[param]) is int and 0<=args[param]<=99999 else None
            r["calls"].append(dict(id_hash=identity(call["id"]),right_function=call["name"]==case["function"],n=n))
    except Exception as e:
        r["error"]=type(e).__name__
    return dict(r,elapsed_s=time.monotonic()-start)


class Resident:
    """Sample only the disposable launcher's descendants. Do not log process names or arguments."""
    def __enter__(self):
        import psutil
        self.root=psutil.Process()
        self.samples=[]
        self.issue=None
        self.stop=threading.Event()
        self.start=time.monotonic()
        self.take()
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
        return self

    def take(self):
        try:
            children=self.root.children(recursive=True)
            require(any(p.name().lower() in ("reflow-engine","reflow-engine.exe") for p in children),
                    "missing Magnitude worker")
            rss=sum(p.memory_info().rss for p in children)
            self.samples.append((time.monotonic()-self.start,rss))
        except Exception as exc:
            self.issue=type(exc).__name__

    def run(self):
        while not self.stop.wait(.1):
            self.take()

    def __exit__(self,*args):
        self.stop.set()
        self.thread.join()
        self.take()

    def result(self):
        times=[0]+[t for t,_ in self.samples]
        return dict(samples=len(self.samples),rss=max((n for _,n in self.samples),default=0),
                    max_gap_s=max((y-x for x,y in zip(times,times[1:])),default=None),issue=self.issue)


def resume_seed(cfg):
    """Resume a recorded startup failure. Never replace even one observed result."""
    system = {"win32":"windows","darwin":"mac"}[cfg["system"]]
    root=Path(__file__).resolve().parents[1]/"evidence"
    key="serving/platform-"+system+"-"+cfg["panel"]+"-setup.jsonl"
    meta=strict_json((root/"runs.json").read_bytes())[key]
    require(meta["outcome"]=="failure" and meta["records"]==2
            and file_hash(root/key)==meta["sha256"],"not an unstarted panel")
    head,row=map(strict_json,(root/key).read_bytes().splitlines())
    old=head["configuration"]
    require(head["id"]==identity(old) and old["revision"]==meta["revision"] and
            {k:v for k,v in cfg.items() if k not in ("revision","resumed")}==
            {k:v for k,v in old.items() if k!="revision"},"different recovery conditions")
    return meta["sha256"],row["seed"]


class Run:
    timer=None

    def __init__(self,path,panel,recover=False):
        self.file=path.open("x",encoding="ascii",newline="\n")
        self.cfg=dict(SPEC,panel=panel,revision=os.environ["GITHUB_SHA"],system=sys.platform,
                      cpus=os.cpu_count(),worker=WORKERS[sys.platform],device="cpu")
        if recover:
            self.cfg["resumed"],seed=resume_seed(self.cfg)
        self.emit(dict(configuration=self.cfg,id=identity(self.cfg)))
        if not recover:
            seed=secrets.randbits(63)
        self.emit(dict(seed=seed))
        self.jobs=list(cases(seed,panel))

    def emit(self,item):
        print(json.dumps(item,sort_keys=True,separators=(",",":"),allow_nan=False),file=self.file,flush=True)
        os.fsync(self.file.fileno())

    def __call__(self,port,key,state,when):
        self.measure(port,key,state,when)
        if when=="after":
            self.file.close()

    def measure(self,port,key,state,when):
        require(state["engine"]=="magnitude" and state["device"]=="cpu" and state["sha256"]==pilot.WEIGHTS
                and state["worker_sha256"]==self.cfg["worker"] and state["tuning_seconds"]==2
                and [state["workload"][k] for k in ("context","concurrency","prefill")]==[4096,1,256],
                "wrong installed worker")
        self.emit(dict(start=when,session_hash=identity(state["session"]),ready_s=state["startup_seconds"]))
        for i in range(self.cfg["rounds"]+self.cfg.get("transfer_rounds",0)):
            jobs=[(t,b) for t,b in self.jobs if t["round"]==i and t["phase"]==when]
            if not jobs:
                continue
            with self.timer or nullcontext(), Resident() as memory, Pulse() as pulse:
                for case,request in jobs:
                    self.emit(dict(offer=ask(port,key,case,request)))
            end=dict(round_end=i,host=distribution(pulse.delay),memory=memory.result())
            if self.timer:
                end["desktop"]=self.timer.delay
            self.emit(end)
        end=status_at(port,key)
        require(end["session"]==state["session"] and end["worker_sha256"]==state["worker_sha256"],
                "worker changed")
        self.emit(dict(end=when,stable=True))


def valid_call_ids(row):
    """Validate every observed ID, even in partial or incorrect answers."""
    ids=[call.get("id_hash") for call in row["calls"]]
    return (all(isinstance(item,str) and re.fullmatch("[0-9a-f]{64}",item) for item in ids)
            and len(ids)==len(set(ids)))


def correct(row):
    calls=row["calls"]
    return bool(valid_call_ids(row) and row["error"] is None and row["http_status"]==200 and
                len(calls)==len(row["expected"]) and
                all(t["right_function"] is True and type(t["n"]) is int and t["n"]==n
                    for n,t in zip(row["expected"],calls)))


def grade(records):
    return score(records,SPEC,cases,POLICIES)


def score(records,spec,generate,policies,*,desktop=False,invalid=(),workers=WORKERS):
    rounds=spec["rounds"]
    total=rounds+spec.get("transfer_rounds",0)
    _,candidate=policies
    cfg=records[0]["configuration"]
    require(records[0]["id"]==identity(cfg) and all(cfg[k]==v for k,v in spec.items()) and
            cfg["worker"]==workers[cfg["system"]] and cfg["device"]=="cpu" and
            re.fullmatch("[a-f0-9]{40}",cfg["revision"]),"changed configuration")
    if "resumed" in cfg:
        require((cfg["resumed"],records[1]["seed"])==resume_seed(cfg),"recovery changed the draw")
    jobs=list(generate(records[1]["seed"],cfg["panel"]))
    iterator=iter(records[2:])
    first=None
    results=[]
    coverage=[]
    callbacks=[]
    for phase in ("before","after"):
        header=next(iterator)
        first=first or header
        require(header["start"]==phase and 0<header["ready_s"]==first["ready_s"]
                and re.fullmatch("[0-9a-f]{64}",header["session_hash"])
                and header["session_hash"]==first["session_hash"],"unmatched session")
        for i in range(total):
            tasks=[t for t,_ in jobs if t["round"]==i and t["phase"]==phase]
            if not tasks:
                continue
            data=[]
            for task in tasks:
                row=next(iterator)["offer"]
                require(all(row[k]==v for k,v in task.items()) and row["elapsed_s"]>0,"unmatched offer")
                if row["error"] is None:
                    require(row["http_status"]==200 and 0<=row["queue_ms"]<=1000*row["elapsed_s"]+.01,
                            "missing status or wait")
                data.append(row)
            observation=next(iterator)
            require(observation["round_end"]==i,"lost round")
            mem=observation["memory"]
            host=observation["host"]
            valid=bool(i not in invalid and all(valid_call_ids(row) for row in data)
                       and mem["samples"]>=2 and not mem["issue"] and 0<=mem["max_gap_s"]<=spec["max_gap_s"]
                       and 0<mem["rss"]<=spec["max_rss"] and type(host["n"]) is int
                       and host["n"]>0 and 0<=host["p99"]<=spec["max_wake_ms"])
            if desktop:
                ui=observation["desktop"]
                valid=bool(valid and type(ui["n"]) is int and ui["n"]>0 and 0<=ui["p99"]<=spec["max_wake_ms"])
                callbacks.append(ui["p99"])
            coverage.append((valid,mem["rss"],host["p99"]))
            for row in data:
                right=correct(row)
                results.append(dict(row,correct=right,credit=right and valid and row["elapsed_s"]<=spec["budget_s"]))
        require(next(iterator)==dict(end=phase,stable=True),"missing boundary")
    require(not list(iterator) and len(results)==24*total,"incomplete outcome")
    groups={}
    for k in (["all",1,2,3]+(["transfer"] if total>rounds else [])):
        selected=range(rounds,total) if k=="transfer" else range(rounds)
        arms={}
        scores={}
        for variant in policies:
            subset=[r for r in results if r["round"] in selected and r["variant"]==variant
                    and (k in ("all","transfer") or len(r["expected"])==k)]
            arms[variant]=dict(offers=len(subset),correct=sum(r["correct"] for r in subset),
                credit=sum(r["credit"] for r in subset),
                incomplete=sum(r["error"] is not None for r in subset),
                rejected=sum(r["http_status"] not in (None,200) for r in subset),
                late=sum(r["elapsed_s"]>spec["budget_s"] for r in subset),
                elapsed=distribution(r["elapsed_s"] for r in subset),
                queue_ms=distribution(r["queue_ms"] for r in subset))
            scores[variant]={(r["round"],r["pair"]):r for r in subset}
        a,b=(scores[v] for v in policies)
        require(set(a)==set(b),"unpaired")
        delta=[sum(int(b[j]["credit"])-int(a[j]["credit"]) for j in a if j[0]==i) for i in selected]
        groups[str(k)] = dict(arms=arms,delta=delta,paired_95=paired_interval(delta),
            lost=sum(r["correct"] and not b[j]["correct"] for j,r in a.items()),
            lost_credit=sum(r["credit"] and not b[j]["credit"] for j,r in a.items()))
    all_cases=groups["all"]
    eligible=all(x[0] for x in coverage)
    order=all_cases["arms"][candidate]
    gate=bool(eligible and groups["2"]["paired_95"][0]>0 and
              not all_cases["lost"] and not all_cases["lost_credit"] and
              not order["late"] and not order["incomplete"] and not order["rejected"])
    result=dict(groups=groups,eligible=eligible,panel_pass=gate,serving_gain=False,ready_s=first["ready_s"],
                peak_rss=max(x[1] for x in coverage),host=distribution(x[2] for x in coverage))
    if desktop:
        result["desktop"]=distribution(callbacks)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path)
    p.add_argument("--panel",choices=("a","b"))
    p.add_argument("--recover", action="store_true")
    args=p.parse_args()
    if args.panel:
        require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("REFLOW_RUNNER_TYPE")=="github-hosted",
                "only on disposable runners")
        pilot.main(Run(args.ledger,args.panel,args.recover))
    print(json.dumps(grade(list(map(strict_json,args.ledger.read_bytes().splitlines()))),indent=2,sort_keys=True))
