"""Summarize simulated service. No device, correctness or promotion claim."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from functools import lru_cache
import json
from math import ceil
from pathlib import Path
from random import Random
from statistics import mean

from .measure import file_hash, identity
from .simulation import require, RESERVE
from .sim_study import (SCENARIOS, PROBES, arms, PANELS, ROUNDS, MARK, SOURCES, ROOT,
                        draws, grade, verify)


def percentile(counts, q):
    count=sum(counts.values())
    n=ceil(q*count)
    for value, freq in sorted(counts.items()):
        n-=freq
        if n<=0:
            return value
    return None


def ms(counts, q):
    n=percentile(counts,q)
    return None if n is None else n/1000


@lru_cache(maxsize=3)
def samples(n):
    rng=Random(313)
    return [tuple(rng.choices(range(n),k=n)) for _ in range(4000)]


def interval(deltas):
    # Sample entire rounds, never individual tokens or requests.
    n=len(deltas)
    values=sorted(sum(deltas[i] for i in ix) for ix in samples(n))
    return [values[i]/n for i in (99,3899)]


def aggregate(seq):
    counts=Counter()
    queue, first, latency, gaps=Counter(),Counter(),Counter(),Counter()
    max_poll=max_reserved=max_kv=0
    for jobs,record,c in seq:
        counts.update(grade(record,jobs,c))
        for k in ("elapsed","prime_us","capture_us","release_us","replay","eager","prefills",
                  "processed","skipped","returned","evicted","fallback","discarded"):
            counts[k]+=record[k]
        max_poll=max(max_poll,record["poll_max"])
        max_reserved=max(max_reserved,record["peak"])
        max_kv=max(max_kv,record["kv_peak_pages"])
        gaps.update({int(k):v for k,v in record["gaps"].items()})
        for job,(status,q,ttft,wall,hits,n) in zip(jobs,record["rows"]):
            if job.cancel is not None:
                continue
            queue[q]+=1
            if status=="complete":
                first[ttft]+=1
                latency[wall]+=1
                counts["hits"]+=hits
    elapsed=counts["elapsed"]/1e6
    # The deliberate cancellation is in wall time and the inter-event histogram.
    # It never earns useful throughput. Immediate rejections have zero queue.
    complete=counts["valid"]+counts["invalid"]
    require(complete+counts["rejected"]==counts["offered"],"incomplete cohort")
    return dict(**counts,failures=counts["offered"]-counts["credit"],completed=complete,
                queue_p95_ms=ms(queue,.95),first_p95_ms=ms(first,.95),
                p50_ms=ms(latency,.5),p95_ms=ms(latency,.95),p99_ms=ms(latency,.99),
                intertoken_p95_ms=ms(gaps,.95),poll_max_us=max_poll,peak_bytes=max_reserved,
                kv_peak_pages=max_kv,tokens_s=round(counts["tokens"]/elapsed,5),
                completions_s=round(complete/elapsed,5),credits_s=round(counts["credit"]/elapsed,5))


def compare(base,trial,*,slab=False):
    deltas=[]
    gained=lost=lost_valid=changed_hits=0
    for (jobs,a,c), (other,b,d) in zip(base,trial,strict=True):
        require(jobs==other and (c==d or slab and c.name=="pinned" and d.name=="tight" and
                {**asdict(c),"name":"tight","returns_memory":True}==asdict(d)),"unmatched pairing")
        diff=grade(b,jobs,d)["credit"]-grade(a,jobs,c)["credit"]
        deltas.append(diff)
        for job,x,y in zip(jobs,a["rows"],b["rows"]):
            if job.cancel is not None:
                continue
            va=x[0]=="complete" and job.valid
            vb=y[0]=="complete" and job.valid
            left=va and x[3]<=job.budget
            right=vb and y[3]<=job.budget
            lost_valid+=int(va and not vb)
            gained+=int(right and not left)
            lost+=int(left and not right)
            changed_hits+=int(x[4]!=y[4])
    require(sum(deltas)==gained-lost,"inconsistent paired score")
    # Opposite directions reuse the same two streams. Resample them together.
    require(len(deltas)==2*PANELS*ROUNDS,"incomplete crossover")
    grouped=[(a+b)/2 for a,b in zip(deltas[0::2],deltas[1::2])]
    panels=[]
    for i in range(PANELS):
        block=grouped[i*ROUNDS:(i+1)*ROUNDS]
        panels.append(dict(delta=block,mean=mean(block),paired_95=interval(block)))
    return dict(panels=panels,gained=gained,lost=lost,lost_valid=lost_valid,
                changed_hits=changed_hits,mean=mean(grouped),paired_95=interval(grouped))


def report(path):
    # Trust no totals or timing fields until the whole experiment is rebuilt.
    checked=verify(path)
    data={}
    series=defaultdict(list)
    observations=path.read_bytes().splitlines()
    it=iter(observations)
    header=json.loads(next(it))
    cfg=header["frozen"]
    require(identity(cfg)==header["sha256"] and cfg["kind"]==MARK and
            cfg["sources"]=={n:file_hash(ROOT/n) for n in SOURCES} and
            cfg["scenarios"]==[asdict(c) for c in SCENARIOS],"unknown simulation setup")
    seeds=set()
    for i in range(2*PANELS*ROUNDS):
        draw=json.loads(next(it))
        seed=draw["seed"]
        require(seed not in seeds and seed not in cfg["training"] and draw["panel"]==(i//2)//ROUNDS and
                draw["trial"]==(i//2)%ROUNDS and draw["direction"]==i%2 and
                draw["requests"]==[asdict(j) for j in draws(seed)] and
                identity(draw["requests"])==draw["workload"],"draw mismatch")
        seeds.add(seed)
        for c in SCENARIOS:
            reverse=c.name=="reverse_ties"
            jobs=dict(cold=draws(seed,reverse),warm=draws(draw["warm_seed"],reverse))
            frozen=cfg["profiles"]["reference" if reverse else c.name]
            for f in arms(c) if i%2==0 else arms(c)[::-1]:
                v=json.loads(next(it))
                key=PROBES[f].key if f in PROBES else frozen["picks"][f]
                require((v["case"],v["policy"],v["setting"])==(c.name,f,key),
                        "changed setting")
                for label in ("cold","warm"):
                    series[c.name,f,label].append((jobs[label],v[label],c))
    require(json.loads(next(it))==dict(end=MARK,frozen=header["sha256"]) and not list(it),
            "incomplete or trailing observations")
    for c in SCENARIOS:
        selection=cfg["profiles"]["reference" if c.name=="reverse_ties" else c.name]
        simple,static=selection["simple"],selection["static"]
        stats,comparisons={},{}
        for label in ("cold","warm"):
            stats[label]={f:aggregate(series[c.name,f,label]) for f in arms(c)}
            comparisons[label]={}
            pairs=[(simple,"fixed_joint"),(simple,"adaptive"),(static,"adaptive")]
            if c.name in ("tight","pinned"):
                pairs.extend([("large_off","large_adaptive"),("small_off","small_adaptive"),
                              ("large_adaptive","small_adaptive"),("large_adaptive","small_off")])
            for a,b in pairs:
                comparisons[label][a+"_to_"+b]=compare(series[c.name,a,label],series[c.name,b,label])
        # Include simulated search and preparation. Time payback is meaningful
        # only if both panels gained credit without losing an eligible answer.
        search=selection["offline_tuning_us"] if c.name!="reverse_ties" else 0
        saved=sum(stats[label][static]["elapsed"]-stats[label]["adaptive"]["elapsed"]
                  for label in ("cold","warm"))
        comp=[comparisons[label][static+"_to_adaptive"] for label in ("cold","warm")]
        gain=all(all(p["paired_95"][0]>0 for p in v["panels"]) and not v["lost_valid"] for v in comp)
        payback=ceil(search*2*ROUNDS*PANELS/saved) if search and gain and saved>0 else None
        data[c.name]=dict(settings=selection["picks"],best_simple=simple,best_fixed=static,
                          tuning_us=search,phases=stats,compared=comparisons,
                          simulated_tuning_payback_pairs=payback)
    slab={}
    if {"pinned","tight"}.issubset(data):
        for f in PROBES:
            slab[f]=compare(series["pinned",f,"warm"],series["tight",f,"warm"],slab=True)
    require(file_hash(path)==checked["digest"],"ledger changed during summary")
    return dict(kind=MARK,ledger=checked["digest"],hardware_measurement=False,simulated=True,
                measured_payback=None,promotion=False,checks=cfg["controls"],slab=slab,cases=data)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger",type=Path)
    args=parser.parse_args()
    print(json.dumps(report(args.ledger),indent=2,sort_keys=True))
