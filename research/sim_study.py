"""Freeze a search, generate two fresh panels and deterministically replay every phase."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, replace
from functools import lru_cache
import json
import os
from pathlib import Path
import random
import secrets
import subprocess

from .measure import identity, file_hash
from .sim_check import FOUR, checks
from .simulation import Cost, Policy, Job, Memory, Cache, MIB, RESERVE, phase, require

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("research/simulation.py","research/control.py","research/sim_check.py",
           "research/sim_study.py","research/sim_summary.py","research/measure.py",
           "research/SCENARIOS.md","evidence/serving/four.jsonl")
FAMILIES=("serial","batch","chunk","prefix","graphs","fixed_joint","adaptive")
SIMPLE=FAMILIES[:5]
# These ablations run even if tuning selects a setting with no slab return.
PROBES={name:Policy(8,size,448,True,graphs) for name,size,graphs in (
    ("large_off",1024,"off"),("large_adaptive",1024,"adaptive"),
    ("small_off",256,"off"),("small_adaptive",256,"adaptive"))}


def arms(cost):
    return FAMILIES+tuple(PROBES) if cost.name in ("tight","pinned") else FAMILIES

SCENARIOS=(Cost(),Cost("tight",room=1000*MIB),Cost("pinned",room=1000*MIB,returns_memory=False),
           Cost("no_saving",replay=9_400),Cost("slow_capture",capture=100_000),Cost("reverse_ties"))
DEVELOPMENT=(714830,509112,130942,904615)
PANELS=2
ROUNDS=8
PRIME=tuple((f"doc{i}",16) for i in range(3))+(("source",24),)
COLUMNS=["status","queue_us","first_us","e2e_us","hit_tokens","generated"]
MARK="simulation-only-v1"


def grid():
    yield "serial",Policy(1,1024,256,False,"off")
    for batch in (4,8):
        for pages in (256,448):
            for chunk in (256,1024):
                for family,prefix,graphs in (
                        ("batch" if chunk==1024 else "chunk",False,"off"),
                        ("prefix",True,"off"),("graphs",False,"fixed"),
                        ("fixed_joint",True,"fixed"),("adaptive",True,"adaptive")):
                    yield family,Policy(batch,chunk,pages,prefix,graphs)


@lru_cache(maxsize=1)
def shape_sample():
    """Use lengths and task types only. Never recycle the answer as a GPU result."""
    d=list(map(json.loads,FOUR.read_bytes().splitlines()))
    modes=[j["mode"] for j in d[2]["tasks"]]
    observations=d[3]["phases"][0]["rows"]
    return tuple((modes[r["id"]],r["input_tokens"],r["output_tokens"]) for r in observations)


def draws(seed, reverse=False):
    rng=random.Random(seed)
    waves=[0,rng.randint(150,340)*1000,rng.randint(700,1100)*1000,rng.randint(1300,2100)*1000]
    requests=[]
    for i in range(32):
        at=waves[i//8]
        if i%4==3 or i==0:
            mode="code"
            inp=rng.choice((1024,2048,3072))
            out=rng.choice((96,128,160))
            cap=192
            prefix,shared="source",384
            budget=1_900_000
        else:
            mode,inp,out=rng.choice(shape_sample())
            cap=64
            prefix,shared=(f"doc{rng.randrange(3)}",256) if inp>256 else ("",0)
            budget={"text":400_000,"schema":650_000,"tools":950_000}[mode]
        requests.append(Job(i,at,mode,inp,cap,out,budget,prefix,shared,
                            valid=i!=9,cancel=65_000 if i==0 else None))
    if reverse:
        requests=[replace(requests[i^7],idx=i) for i in range(32)]
    return requests


def both(policy,cost,jobs,warm_jobs):
    require(jobs!=warm_jobs,"the preceding workload must differ from the warm evaluation")
    memory=Memory(policy,cost)
    cold=phase(policy,cost,jobs,memory,Cache(memory.pages,policy.prefix),Counter())
    # Explicitly discard the cold KV contents at an idle boundary. All policies
    # see the same serial priming workload. Only graphs persist across phases.
    warm=phase(policy,cost,warm_jobs,memory,Cache(memory.pages,policy.prefix),
               Counter(cold["histogram"]),PRIME)
    return cold,warm


def grade(record,jobs,cost):
    require(len(record["rows"])==len(jobs) and record["peak"]+RESERVE<=cost.room
            and record["poll_max"]<=cost.host_limit,"missing or ineligible simulated phase")
    counts=Counter(dict.fromkeys(("offered","credit","valid","invalid","rejected","late",
                                  "cancel_checks","tokens"),0))
    pending={i:(kind,lag) for i,kind,lag in record["interrupts"]}
    require(len(pending)==len(record["interrupts"]),"duplicate interruption")
    for j,(status,queue,first,e2e,hits,emitted) in zip(jobs,record["rows"]):
        require(status in ("rejected","capacity","cancelled","complete") and
                0<=queue<=e2e and (first is None or queue<=first<=e2e)
                and (not hits or j.cache_key and hits==16*j.cache_key[1])
                and 0<=emitted<=j.output and 0<=hits<j.prompt and
                j.at+e2e<=record["elapsed"],"invalid arrival record")
        if status=="complete":
            require(emitted==j.output and first is not None and first>queue and
                    (emitted==1 or first<e2e),"incomplete simulated output")
        elif status in ("capacity","rejected"):
            require(not emitted and not hits and first is None and queue==e2e,"work after rejection")
        else:
            require(emitted<j.output and (emitted>0)==(first is not None),"invalid interrupted output")
        if j.cancel is not None:
            require(status=="cancelled" and j.at+e2e>=j.cancel,"cancellation check failed")
            kind,lag=pending.pop(j.idx,("",-1))
            require(kind in ("queued","reserved","prefill","decode") and lag==j.at+e2e-j.cancel
                    and (kind=="decode")==bool(emitted) and
                    (kind!="queued" or (not lag and queue==e2e)), "ambiguous cancellation")
            counts["cancel_checks"]+=1
            counts["cancel_"+kind]+=1
            continue
        require(status!="cancelled","missing request")
        counts["offered"]+=1
        if status!="complete":
            counts["rejected"]+=1
        else:
            counts["late"]+=int(e2e>j.budget)
            counts["invalid"]+=int(not j.valid)
            counts["valid"]+=int(j.valid)
            counts["credit"]+=int(j.valid and e2e<=j.budget)
            counts["tokens"]+=emitted
    require(not pending and counts["offered"]+counts["cancel_checks"]==len(jobs) and
            counts["valid"]+counts["invalid"]+counts["rejected"]==counts["offered"],"lost denominator")
    return counts


def tune(cost):
    scores={}
    families={name:[] for name in FAMILIES}
    for fam,p in grid():
        stats=Counter()
        peak=0
        for index, seed in enumerate(DEVELOPMENT):
            jobs=draws(seed)
            warm=draws(DEVELOPMENT[index^1])
            for tasks,r in zip((jobs,warm),both(p,cost,jobs,warm)):
                stats.update(grade(r,tasks,cost))
                stats["time_us"]+=r["elapsed"]+r["prime_us"]
                stats["capture_us"]+=r["capture_us"]
                stats["release_us"]+=r["release_us"]
                peak=max(peak,r["peak"])
        scores[p.key]=dict(stats,peak=peak)
        families[fam].append(p.key)
    def rank(k):
        t=scores[k]
        return (-t["credit"],-t["valid"],t["time_us"],t["peak"],k)
    picks={k:min(v,key=rank) for k,v in families.items()}
    simple=min(SIMPLE,key=lambda k:rank(picks[k]))
    static=min(FAMILIES[:-1],key=lambda k:rank(picks[k]))
    return dict(candidates=scores,picks=picks,simple=simple,static=static,
                offline_tuning_us=sum(s["time_us"] for s in scores.values()))


def freeze(revision):
    profiles={}
    for cost in SCENARIOS:
        if cost.name=="reverse_ties":
            profiles[cost.name]=dict(reuse="reference")
        else:
            profiles[cost.name]=tune(cost)
    manifest=dict(kind=MARK,revision=revision,sources={n:file_hash(ROOT/n) for n in SOURCES},
                  measured_gpu=None,promotion=False,scenarios=[asdict(c) for c in SCENARIOS],
                  families=list(FAMILIES),probes={k:v.key for k,v in PROBES.items()},
                  training=list(DEVELOPMENT),panels=PANELS,rounds=ROUNDS,
                  shapes=shape_sample(),initial=PRIME,columns=COLUMNS,controls=checks(),profiles=profiles)
    return dict(frozen=manifest,sha256=identity(manifest))


def records(header, seeds):
    require(len(seeds)==len(set(seeds))==PANELS*ROUNDS*2 and set(seeds).isdisjoint(DEVELOPMENT)
            and all(type(v) is int and 0<=v<2**63 for v in seeds),"repeated or invalid draws")
    policies={p.key:p for _,p in grid()}
    profiles=header["frozen"]["profiles"]
    observed=set()
    for i,seed in enumerate(seeds):
        jobs=draws(seed)
        digest=identity([asdict(j) for j in jobs])
        require(digest not in observed,"duplicate arrival trace")
        observed.add(digest)
        warm_seed=seeds[i^1]
        yield dict(panel=(i//2)//ROUNDS,trial=(i//2)%ROUNDS,direction=i%2,
                   seed=seed,warm_seed=warm_seed,workload=digest,requests=[asdict(j) for j in jobs])
        for c in SCENARIOS:
            order=arms(c) if i%2==0 else arms(c)[::-1]
            reverse=c.name=="reverse_ties"
            tasks=draws(seed,reverse) if reverse else jobs
            warm_tasks=draws(warm_seed,reverse)
            profile=profiles["reference" if reverse else c.name]
            for family in order:
                p=PROBES[family] if family in PROBES else policies[profile["picks"][family]]
                run=both(p,c,tasks,warm_tasks)
                for phase_record,work in zip(run,(tasks,warm_tasks)):
                    grade(phase_record,work,c)
                yield dict(case=c.name,policy=family,setting=p.key,cold=run[0],warm=run[1])


def line(obj):
    return (json.dumps(obj,separators=(",",":"),allow_nan=False)+"\n").encode()


def run(target):
    revision=subprocess.check_output(["git","rev-parse","HEAD"],text=True,cwd=ROOT).strip()
    require(not subprocess.check_output(["git","status","--porcelain","--",*SOURCES],cwd=ROOT),
            "commit all inputs before drawing")
    with target.open("xb") as f:
        header=freeze(revision)
        f.write(line(header))
        f.flush()
        os.fsync(f.fileno())
        seeds=[secrets.randbits(63) for _ in range(2*PANELS*ROUNDS)]
        for record in records(header,seeds):
            f.write(line(record))
            if "seed" in record:
                f.flush()
        f.write(line(dict(end=MARK,frozen=header["sha256"])))
    return verify(target)


def verify(target):
    with target.open("rb") as f:
        head=json.loads(f.readline())
        revision=head["frozen"]["revision"]
        seeds=[v["seed"] for v in map(json.loads,f) if "seed" in v]
    require(len(revision)==40 and all(ch in "0123456789abcdef" for ch in revision),"unknown revision")
    header=freeze(revision)
    with target.open("rb") as f:
        require(f.readline()==line(header),"training or source drift")
        for i,expected in enumerate(records(header,seeds)):
            require(f.readline()==line(expected),f"simulation diverged at observation {i}")
        require(f.readline()==line(dict(end=MARK,frozen=header["sha256"])) and not f.read(1),
                "truncated simulation or extra data")
    return dict(digest=file_hash(target),traces=len(seeds),settings_per_scenario=len(list(grid())),
                pairs=len(seeds)*sum(len(arms(c)) for c in SCENARIOS),hardware_result=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    g=parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--write",type=Path,help="new file, draws only after recording the frozen selection")
    g.add_argument("--verify",type=Path,help="retrain and replay from the recorded inputs")
    args=parser.parse_args()
    print(json.dumps(run(args.write) if args.write else verify(args.verify),sort_keys=True))
