"""Replay a completed serial burst with fixed service demands. No new inference."""
from __future__ import annotations

import itertools
import json
from pathlib import Path

from .measure import distribution, file_hash
from .slots import workload, comparison, require

ROOT=Path(__file__).resolve().parents[1]/"evidence"
POLICIES=("fifo","deadline","defer")


def choose(policy,targets,now,owed):
    """Grant a single permit. After a bypass, grant the oldest pending ticket."""
    if policy=="fifo" or owed:
        return 0
    if policy=="deadline":
        return min(range(len(targets)),key=targets.__getitem__)
    require(policy=="defer","unknown discipline")
    return next((i for i,due in enumerate(targets) if due>now),0)


def play(policy,original,due,cost):
    # The original in-flight job is fixed and all remaining jobs are waiting
    # before its first completion. No new task arrives during these choices.
    pending=original[1:]
    result=original[:1]
    now=cost[result[0]]
    owed=False
    while pending:
        j=choose(policy,[due[i] for i in pending],now,owed)
        owed=policy=="defer" and j!=0
        result.append(pending.pop(j))
        now+=cost[result[-1]]
    return result


def replay(phase,tasks,scale=1.0,*,upper=False):
    rows=phase["rows"]
    require(phase["eligible"] and all(r["correct"] and r["cached_tokens"]==0
            and r["status"]=="complete" for r in rows),"requires complete serial work without prefix reuse")
    arrival={j["id"]:j["at_ms"] for j in tasks}
    due={j["id"]:j["at_ms"]+j["budget_ms"] for j in tasks}
    finish={r["id"]:arrival[r["id"]]+r["e2e_ms"] for r in rows}
    admit={r["id"]:arrival[r["id"]]+r["dispatch_wait_ms"]+r["server_queue_ms"] for r in rows}
    original=sorted(finish,key=finish.get)
    require(len(original)==len(rows)==len(tasks)==8 and original==sorted(admit,key=admit.get)
            and arrival[original[0]]==0,"ambiguous order")
    cost={}
    clock=0
    residual=[]
    for i in original:
        residual.append(abs(admit[i]-clock))
        require(residual[-1]<10 and finish[i]>clock,"not a contiguous single-server trace")
        cost[i]=scale*(finish[i]-clock)
        clock=finish[i]
    require(cost[original[0]]>max(arrival[r["id"]]+r["dispatch_wait_ms"] for r in rows),
            "first completion before last dispatch")
    def evaluate(order):
        finish_times=list(itertools.accumulate(cost[i] for i in order))
        return {i for i,t in zip(order,finish_times) if t<=due[i]}
    baseline=evaluate(original)
    if scale==1.0:
        require(baseline=={r["id"] for r in rows if r["e2e_ms"]<=r["budget_ms"]}
                and len(baseline)==phase["credited"],"original not recovered")
    plans={name:play(name,original,due,cost) for name in POLICIES}
    if upper:
        # Exhaust all 7! suffixes. Break ties toward the baseline's timely tasks.
        def score(order):
            right=evaluate(order)
            return len(right),len(right & baseline)
        plans["oracle"]=max(([original[0],*p] for p in itertools.permutations(original[1:])),key=score)
    report={}
    for name,order in plans.items():
        right=evaluate(order)
        end=dict(zip(order,itertools.accumulate(cost[i] for i in order)))
        report[name]=dict(order=order,timely=len(right),gained=sorted(right-baseline),lost=sorted(baseline-right),
                          worst_tardiness_ms=max(max(0,end[i]-due[i]) for i in order))
    return dict(outcomes=report,max_residual_ms=max(residual))


def study():
    key="serving/slots.jsonl"
    expected=json.loads((ROOT/"runs.json").read_bytes())[key]["sha256"]
    require(file_hash(ROOT/key)==expected,"changed source ledger")
    data=list(map(json.loads,(ROOT/key).read_bytes().splitlines()))
    comparison(data)
    selected=[d for d in data if d.get("permits")==1 and not d["reuse"]]
    require([d["trial"] for d in selected]==list(range(6)),"missing serial phases")
    outcomes={}
    for factor in (.75,1.,1.25,2.):
        for p,label in enumerate(("cold","warm")):
            cases=[replay(d["phases"][p],workload(data[2+5*i]["slot_draw"],False),
                          factor,upper=factor==1.) for i,d in enumerate(selected)]
            table={}
            for name in cases[0]["outcomes"]:
                rows=[c["outcomes"][name] for c in cases]
                table[name]=dict(timely=sum(r["timely"] for r in rows),
                                 gained=sum(len(r["gained"]) for r in rows),
                                 lost=sum(len(r["lost"]) for r in rows),
                                 worst_tardiness_ms=distribution(r["worst_tardiness_ms"] for r in rows))
            outcomes[f"{label}-{factor:g}"]=dict(summary=table,rounds=cases if factor==1. else None)
    return dict(source=expected,source_host=data[0]["configuration"]["hardware"],observations=96,
                simulation=True,gpu_measured=False,serving_gain=False,scenarios=outcomes)


if __name__=="__main__":
    print(json.dumps(study(),sort_keys=True,indent=2,allow_nan=False))
