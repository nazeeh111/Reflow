"""Derive allocator operations from frozen simulated arrivals. No GPU timings."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from reflow.protocols import require
from . import sim_study as study
from . import simulation as sim
from .measure import file_hash, identity

SOURCE=Path(__file__).resolve().parents[1]/"evidence/simulation/replays.jsonl"
LEDGER="45681791be73986bfa782c0039b4d429e78e0ccaf85a05a0b82878d5af7d45c8"
# Synthetic graph sizes straddle 2 and 4 MiB pool charge boundaries.
NODES={1:112,2:113,4:240,8:241}


class Record(sim.Cache):
    """Observe the original policy. Do not alter admission or finish behavior."""
    def __init__(self,pages,enabled=True):
        super().__init__(pages,enabled)
        self.ops=[]

    def acquire(self,job,now,active):
        if not self.ops:
            self.ops.append(("open",self.capacity,tuple(self.lru)))
        before=set(self.lru)
        live=super().acquire(job,now,active)
        key=job.cache_key if self.enabled else None
        if live is None:
            self.ops.append(("wait",job.idx,job.blocks,key))
        else:
            self.ops.append(("reserve",job.idx,job.blocks,key,
                             live.hit//sim.BLOCK,tuple(sorted(before-set(self.lru)))))
        return live

    def check(self,active):
        super().check(active)
        if self.ops and self.ops[-1][0]!="fence":
            self.ops.append(("fence",self.used(active)))

    def finish(self,live,cancelled):
        super().finish(live,cancelled)
        self.ops.append(("release",live.job.idx,cancelled))


def streams(*,full=False):
    require(file_hash(SOURCE)==LEDGER,"unrecognized simulation")
    costs={c.name:c for c in study.SCENARIOS if full or c.name in ("tight","pinned")}
    settings={p.key:p for _,p in study.grid()}
    observed=set()
    with SOURCE.open("rb") as file:
        for record in map(json.loads,file):
            if "seed" in record:
                seed=record["seed"]
                jobs=study.draws(seed)
                warm_seed=record["warm_seed"]
                warm=study.draws(warm_seed)
                require(json.loads(study.line([vars(j) for j in jobs]))==record["requests"],
                        "incorrect arrivals")
            if record.get("case") not in costs or (not full and record["policy"] not in study.PROBES):
                continue
            key=(seed,record["case"],record["policy"])
            require(key not in observed,"duplicate scenario")
            observed.add(key)
            cost=costs[record["case"]]
            policy=settings[record["setting"]]
            if record["policy"] in study.PROBES:
                require(policy==study.PROBES[record["policy"]],"changed policy")
            if cost.name=="reverse_ties":
                jobs=study.draws(seed,True)
                warm=study.draws(warm_seed,True)
            memory=sim.Memory(policy,cost)
            demand=Counter()
            for label,work,prime in (("cold",jobs,()),("warm",warm,study.PRIME)):
                cache=Record(memory.pages,policy.prefix)
                result=sim.phase(policy,cost,work,memory,cache,demand,prime)
                require(json.loads(study.line(result))==record[label],"simulation changed")
                demand=Counter(result["histogram"])
                yield (*key,label),cache.ops,tuple(memory.graphs),result
    require(len(observed)==(1600 if full else 256),"incomplete replays")


def audit(ops):
    """Check group ownership and space independently of the simulated Cache."""
    (begin,capacity,prime),*actions=ops
    require(begin=="open" and capacity in (256,448) and len(set(prime))==len(prime),"bad initial inventory")
    groups=dict.fromkeys(prime,0)
    live={}
    ended=set()
    free=capacity-sum(k[1] for k in groups)
    peak=fenced=capacity-free
    stats=Counter()
    for op in actions:
        kind,i=op[:2]
        if kind=="fence":
            require(capacity-free==i,"inconsistent occupancy")
            fenced=max(fenced,i)
            continue
        stats[kind]+=1
        if kind in ("wait","reserve"):
            require(i not in live and i not in ended,"duplicate live or finished request")
            size,key=op[2:4]
            hit=key[1] if key in groups else 0
            private=size-hit
            require(private>0,"missing private continuation")
            possible=free+sum(k[1] for k,n in groups.items() if n==0 and k!=key)
            if kind=="wait":
                require(private>possible,"spurious refusal")
                continue
            require(op[4]==hit and private<=possible,"wrong hit or infeasible grant")
            for victim in op[5]:
                require(victim!=key and groups.get(victim)==0,"live prefix selected for eviction")
                free+=victim[1]
                stats["evicted_pages"]+=victim[1]
                del groups[victim]
            if hit:
                groups[key]+=1
                stats["hits"]+=1
                if groups[key]>1:
                    stats["shared"]+=1
            free-=private
            live[i]=(key,hit,private)
        else:
            require(kind=="release" and i in live and type(op[2]) is bool,"unknown release")
            key,hit,private=live.pop(i)
            ended.add(i)
            free+=private
            if op[2]:
                stats["cancelled_live"]+=1
            if hit:
                require(groups[key]>0,"dangling prefix")
                groups[key]-=1
            elif not op[2] and key and key not in groups:
                require(private>=key[1],"unbacked publication")
                groups[key]=0
                free-=key[1]
        require(0<=free<=capacity,"invalid capacity")
        peak=max(peak,capacity-free)
    require(not live and not any(groups.values()),"leaked live requests")
    return dict(stats,peak=peak,fenced=fenced)


def graph_history(buckets):
    """Independent pooled-cost prediction for graph insertion, retirement and reuse."""
    granule=2<<20
    peak=0
    graphs=0
    launches=0
    rows=[]
    for order in (buckets,tuple(reversed(buckets))):
        for sign in (1,-1):
            for bucket in order:
                size=NODES[bucket]
                graphs+=sign
                launches+=sign*size
                raw=graphs*(256<<10)+launches*(16<<10)
                live=((raw+granule-1)//granule)*granule
                peak=max(peak,live)
                rows.append((sign*size,graphs,launches,live,peak))
    require(graphs==launches==0,"unbalanced graph history")
    return rows


def replay(check=None):
    families={}
    sequences=[]
    graphs=[]
    for key,ops,buckets,result in streams():
        totals=audit(ops)
        exact=totals.pop("peak")
        require(exact>=totals.pop("fenced")==result["kv_peak_pages"] and
                totals.get("evicted_pages",0)==result["evicted"],"wrong inventory peak or eviction count")
        name="/".join(key[1:])
        counts=families.setdefault(name,Counter())
        counts.update(totals)
        counts.update(phases=1,offers=len(result["rows"]),understated=int(exact>result["kv_peak_pages"]),
                      denied=sum(row[0] in ("rejected","capacity") for row in result["rows"]))
        sequences.append(identity((key,ops)))
        if check:
            check(ops)
        if buckets:
            graphs.append(graph_history(buckets))
    require(len(sequences)==512 and len(families)==16 and all(v["phases"]==32 for v in families.values()),
            "wrong number of replayed phases")
    # Also probe every nonempty subset of the four modeled buckets explicitly.
    extras=[graph_history(tuple(b for i,b in enumerate(sim.BUCKETS) if mask & 1<<i)) for mask in range(1,16)]
    summary=dict(source=LEDGER,operations=identity(sequences),groups=families,
                 graph_histories=len(graphs),boundary_probes=len(extras),
                 graph_actions=sum(map(len,graphs+extras)),graph_digest=identity(graphs+extras),
                 inference=False,gpu_measured=False,physical_bytes_reclaimed=None)
    return summary,graphs+extras


def all_peaks():
    """Recover occupancy between admission decisions without modifying the original ledger."""
    changes=[]
    summary={}
    for key,ops,_,result in streams(full=True):
        seed,scenario,policy,phase=key
        counts=audit(ops)
        exact,old=counts["peak"],counts["fenced"]
        require(exact>=old==result["kv_peak_pages"] and counts.get("evicted_pages",0)==result["evicted"],
                "recorded launch-boundary occupancy disagrees")
        if exact>old:
            changes.append(dict(seed=seed,scenario=scenario,policy=policy,phase=phase,
                                capacity=ops[0][1],recorded=old,peak=exact))
        label="/".join(key[1:])
        group=summary.setdefault(label,dict(recorded=0,peak=0,phases=0,arrivals=0))
        group.update(recorded=max(group["recorded"],old),peak=max(group["peak"],exact),
                     phases=group["phases"]+1,arrivals=group["arrivals"]+len(result["rows"]))
    require(len(summary)==100 and all(x["phases"]==32 for x in summary.values()),"missing phases")
    return dict(source=LEDGER,groups=summary,changes=changes,gpu_measured=False)


if __name__=="__main__":
    import sys
    print(json.dumps(all_peaks() if sys.argv[1:]==["--all"] else replay()[0],indent=2,sort_keys=True))
