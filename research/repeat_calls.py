"""Confirm a second tool template on fresh questions shared across both systems."""
from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
from itertools import permutations
import json
import math
import os
from pathlib import Path
import random
import sys

from reflow.client import strict_json
from reflow.protocols import require
from . import platform_calls as first, package_calls as pilot
from .measure import identity, file_hash
from .tool_order import requests

POLICIES=("isolated","repeat")
ROUNDS=12
ROOT=Path(__file__).resolve().parents[1]/"evidence"
SPEC=dict(first.SPEC,rounds=ROUNDS,instruction=pilot.INSTRUCTIONS["repeat"],
          study="repeat",confidence=.975,paired_systems=True,transfer_rounds=1)


@lru_cache(maxsize=1)
def exclusions():
    """Remove previous prompt tuples, even when the earlier salt or choice differed."""
    used={("lookup",(4,7))}
    receipts=strict_json((ROOT/"runs.json").read_bytes())
    studies=["platform-"+host+"-"+panel for host in ("mac","windows") for panel in ("a","b")]
    controls=["tool-order-1","tool-order-2","selection-08b-a","selection-08b-b","selection-2b","selection-4b"]
    for name in studies+controls:
        path="serving/"+name+".jsonl"
        require(file_hash(ROOT/path)==receipts[path]["sha256"],"changed prompt exclusions")
        for row in map(strict_json,(ROOT/path).read_bytes().splitlines()):
            if name in studies and "offer" in row:
                r=row["offer"]
                used.add((r["function"],tuple(r["expected"])))
            if name in controls and "seed" in row:
                used.update(("lookup",tuple(ns)) for _,_,ns,_ in requests(row["seed"]))
    return frozenset(used)


def cases(seed,panel,*,exclude=exclusions):
    require(type(seed) is int and 0<=seed<2**63 and panel in ("a","b"),"invalid paired draw")
    rng=random.Random(seed)
    used=set(exclude())
    def pool(name,choices):
        draws=[t for t in choices if (name,t) not in used]
        return rng.sample(draws,2*ROUNDS)
    small=pool("lookup",permutations(range(1,10),2))
    doubles=pool("fetch_entry",permutations(range(10,100),2))
    singles=pool("read_number",((i,) for i in range(10,100)))
    triples=[]
    while len(triples)<2*ROUNDS:
        t=tuple(rng.sample(range(10,100),3))
        if ("lookup",t) not in used:
            triples.append(t)
            used.add(("lookup",t))
    for index in range(2*ROUNDS):
        a,b=small[index]
        x,y=doubles[index]
        (one,)=singles[index]
        j,k,m=triples[index]
        tasks=[
            ("lookup",[a,b],f"Call lookup twice in order, first n={a} then n={b}."),
            ("fetch_entry",[x,y],f"Call fetch_entry twice in order, first n={x} then n={y}."),
            ("read_number",[one],f"Call read_number once with n={one}."),
            ("lookup",[j,k,m],f"Call lookup three times in order, first n={j}, then n={k}, then n={m}.")]
        arm="ab"[index%2]
        batch=list(first.paired_jobs(tasks,arm,index//2,rng,ROUNDS,POLICIES))
        if arm==panel:
            yield from batch


def all_cases(seed,panel,*,exclude=exclusions,first_value=10):
    yield from cases(seed,panel,exclude=exclude)
    # The unpartitioned guard uses another draw, distinct names and argument keys.
    rng=random.Random(seed ^ (1<<63))
    start=first_value if panel=="a" else first_value+45
    yield from transfer(rng,panel,start)


def transfer(rng,panel,start):
    a,b,c,d,e,f,g,h=rng.sample(range(start,start+45),8)
    details={
        "read_page":("page","Read one page by number"),
        "stock":("part_id","Check availability of a single part by its ID"),
        "read_row":("row_number","Read one spreadsheet row by number"),
        "get_sample":("index","Get a measurement at one sample index")}
    tasks=[("read_page",[a,b],f"Please retrieve pages {a} and {b}, in that order."),
           ("stock",[c],f"Can you check whether part {c} is available? Only this part, please."),
           ("read_row",[d,e,f],f"Read rows {d}, {e} and {f} in sequence so I can compare them."),
           ("get_sample",[g,h],f"I need two measurements. Get sample {g} first and sample {h} second.")]
    for case,request in first.paired_jobs(tasks,panel,ROUNDS,rng,ROUNDS,POLICIES):
        param,desc=details[case["function"]]
        del request["cache_salt"]
        tool=request["tools"][0]
        desc_obj=tool.get("function",tool)
        desc_obj["description"]=desc
        schema=desc_obj["input_schema" if case["api"]=="messages" else "parameters"]
        schema.update(properties={param:{"type":"integer"}},required=[param])
        yield dict(case,parameter=param,request_id=identity(request)),request


def exact_interval(deltas):
    """Count ordered whole-round bootstrap sums by convolution. Equal tails at 1/80."""
    n=len(deltas)
    require(n>0 and all(type(d) is int for d in deltas),"missing paired changes")
    totals=Counter({0:1})
    for _ in deltas:
        nxt=Counter()
        for key,multiplicity in totals.items():
            for d in deltas:
                nxt[key+d]+=multiplicity
        totals=nxt
    def limit(rank):
        cumulative=0
        for total,freq in sorted(totals.items()):
            cumulative+=freq
            if 80*cumulative>=rank*n**n:
                return total/n
        raise AssertionError("missing bootstrap mass")
    return [limit(1),limit(79)]


class Run(first.Run):
    def __init__(self,path,panel,seed):
        self.file=path.open("x",encoding="ascii",newline="\n")
        self.cfg=dict(SPEC,panel=panel,revision=os.environ["GITHUB_SHA"],system=sys.platform,
                      cpus=os.cpu_count(),worker=first.WORKERS[sys.platform],device="cpu",
                      desktop=sys.platform=="darwin",exclusions=identity(sorted(exclusions())))
        self.emit(dict(configuration=self.cfg,id=identity(self.cfg)))
        self.emit(dict(seed=seed))
        self.jobs=list(all_cases(seed,panel))

    def __call__(self,port,key,state,when):
        if not self.cfg["desktop"]:
            return super().__call__(port,key,state,when)
        # Open the visible client after the installed server's initial RAM check.
        from .foreground import run
        def exercise(timer):
            self.timer=timer
            try:
                first.Run.__call__(self,port,key,state,when)
            finally:
                self.timer=None
        return run(exercise)


def covered(reading,seconds):
    # At most one pending wake at the boundary. A group of short delays
    # cannot account for a longer measurement than all these waits combined.
    percentiles=[reading[k] for k in ("min","p50","p95","p99","max")]
    n=reading["n"]
    if not (type(n) is int and n>=2 and
            all(type(t) in (int,float) and math.isfinite(t) and t>=0 for t in percentiles)
            and sorted(percentiles)==percentiles):
        return False
    # Nearest-rank p99 bounds at least 99% of the delays. Applying the maximum
    # to every wait could make a truncated recording appear to span the work.
    ranks=[1,math.ceil(.50*n),math.ceil(.95*n),math.ceil(.99*n),n]
    previous,prior=0,None
    budget=(n+1)*.05+reading["max"]/1000
    for rank,delay in zip(ranks,percentiles):
        if rank==previous and delay!=prior:
            return False
        budget+=(rank-previous)*delay/1000
        previous,prior=rank,delay
    return budget>=seconds


def safety_checks(records,desktop):
    changes=[]
    calls=[]
    memory_failures=[]
    timer_failures=[]
    invalid_calls=[]
    for row in records:
        if "offer" in row:
            calls.append(row["offer"])
        if "round_end" not in row:
            continue
        require(len(calls)==24,"incomplete round")
        if any(not first.valid_call_ids(item) or
               any(type(c["right_function"]) is not bool or c["n"] is not None and type(c["n"]) is not int
                   for c in item["calls"]) for item in calls):
            invalid_calls.append(row["round_end"])
        seconds=sum(item["elapsed_s"] for item in calls)
        m=row["memory"]
        if not (type(m["samples"]) is int and m["samples"]>=2 and m["issue"] is None and
                      type(m["rss"]) is int and 0<m["rss"]<=SPEC["max_rss"] and
                      0<m["max_gap_s"]<=SPEC["max_gap_s"] and m["samples"]*m["max_gap_s"]>=seconds):
            memory_failures.append(row["round_end"])
        if not covered(row["host"],seconds) or (desktop and not covered(row["desktop"],seconds)):
            timer_failures.append(row["round_end"])
        # Never normalize two wrong answers to a tie if the treatment introduces
        # an extra action, a reorder, an argument change or another new failure.
        for j in range(0,len(calls),2):
            pair={r["variant"]:r for r in calls[j:j+2]}
            old,new=(pair[k] for k in POLICIES)
            def signature(item):
                return [(c["n"],c["right_function"]) for c in item["calls"]]
            if not first.correct(new) and (signature(old)!=signature(new) or
                    any(c["n"] is None or not c["right_function"] for c in new["calls"]) or
                    len(new["calls"])>len(new["expected"]) or
                    [c["n"] for c in new["calls"]]!=new["expected"][:len(new["calls"])]):
                changes.append([new["round"],new["pair"]])
        calls.clear()
    return dict(memory_ok=not memory_failures,timers_ok=not timer_failures,
                invalid_rounds=sorted(set(memory_failures+timer_failures+invalid_calls)),changed_or_invalid_failures=changes)


def grade(records,*,spec=SPEC,generate=all_cases,exclude=exclusions,workers=first.WORKERS):
    cfg=records[0]["configuration"]
    require("resumed" not in cfg and cfg["exclusions"]==identity(sorted(exclude())),"changed exclusions")
    desktop=cfg["system"]=="darwin"
    require(cfg["desktop"] is desktop and cfg["cpus"]==(3 if desktop else 4),"changed host profile")
    checks=safety_checks(records,desktop)
    report=first.score(records,spec,generate,POLICIES,desktop=desktop,invalid=checks["invalid_rounds"],workers=workers)
    primary=report["groups"]["2"]
    primary["paired_97_5_exact"]=exact_interval(primary["delta"])
    report["panel_pass"]=report["panel_pass"] and primary["paired_97_5_exact"][0]>0
    report.update(checks)
    raw=[0]*ROUNDS
    for row in records:
        if "offer" in row:
            item=row["offer"]
            if item["round"]<ROUNDS and len(item["expected"])==2 and first.correct(item):
                raw[item["round"]]+=1 if item["variant"]=="repeat" else -1
    primary.update(correct_delta=raw,correct_97_5_exact=exact_interval(raw))
    groups=[report["groups"][key] for key in ("all","transfer")]
    complete=all(not a["late"] and not a["incomplete"] and not a["rejected"]
                 for group in groups for a in group["arms"].values())
    preserved=all(not g["lost"] and not g["lost_credit"] for g in groups)
    report["quality_pass"]=bool(primary["correct_97_5_exact"][0]>0 and complete and preserved
                                and not report["changed_or_invalid_failures"] and not report["invalid_rounds"])
    report["panel_pass"] &= report["quality_pass"]
    return report


def compare(sets):
    """Both operating systems must actually receive each held-out pair in the same order."""
    require(len(sets)==4 and len({seq[1]["seed"] for seq in sets})==1 and
            len({seq[0]["configuration"]["revision"] for seq in sets})==1,"unmatched draw or source")
    result={}
    for system in ("win32","darwin"):
        reports=[]
        for panel in ("a","b"):
            [data]=[seq for seq in sets if seq[0]["configuration"]["system"]==system and
                    seq[0]["configuration"]["panel"]==panel]
            reports.append(grade(data))
        result[system]=dict(credited=all(report["panel_pass"] for report in reports),
                            quality=all(report["quality_pass"] for report in reports))
    candidate=(all(x["quality"] for x in result.values()) and any(x["credited"] for x in result.values()))
    return dict(systems=result,compatibility_candidate=candidate,serving_gain=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--panel",choices=("a","b"))
    args=p.parse_args()
    if args.panel:
        require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("REFLOW_RUNNER_TYPE")=="github-hosted"
                and len(args.ledger)==1,"only on disposable runners")
        seed=int(os.environ["SHARED_DRAW"])
        pilot.main(Run(args.ledger[0],args.panel,seed))
    sets=[list(map(strict_json,path.read_bytes().splitlines())) for path in args.ledger]
    report=grade(sets[0]) if len(sets)==1 else compare(sets)
    print(json.dumps(report,indent=2,sort_keys=True))
