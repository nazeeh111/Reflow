"""External checks for the scheduling simulation, separate from its policy search."""
from collections import Counter
import heapq
import json
from pathlib import Path
from statistics import mean

from .measure import file_hash, percentile
from .simulation import Cache, Cost, Job, Memory, Policy, phase, require

FOUR = Path(__file__).resolve().parents[1]/"evidence/serving/four.jsonl"
LADDER = "94621b348442bbf46ed738a544de6bb1a280d1e2"


def reconstruct():
    """Replay real request durations with a work-conserving FIFO slot model.

    Residual time includes network and content-dependent costs from the observed
    run. Requests that start together can reach the gateway in a different order.
    This tests queue accounting, never predicts an unobserved device's speed.
    """
    trace=list(map(json.loads,FOUR.read_bytes().splitlines()))
    entry=json.loads((FOUR.parents[1]/"runs.json").read_bytes())["serving/four.jsonl"]
    require(file_hash(FOUR)==entry["sha256"],"changed measured trace")
    table=[]
    for mode in ("dispatch","observed_start"):
        errors=[]
        credits=predicted=misses=0
        for record in trace[2:-1]:
            if "slot_draw" in record:
                arrivals={t["id"]:t["at_ms"] for t in record["tasks"]}
                continue
            for sample in record["phases"]:
                slots=[0.0]*record["permits"]
                def rank(r):
                    queued=r["server_queue_ms"] if mode=="observed_start" else 0
                    return arrivals[r["id"]]+r["dispatch_wait_ms"]+queued
                for r in sorted(sample["rows"],key=rank):
                    require(r["status"]=="complete" and sample["eligible"],"incomplete CPU control")
                    origin=arrivals[r["id"]]
                    offered=origin+r["dispatch_wait_ms"]
                    residual=r["e2e_ms"]-r["dispatch_wait_ms"]-r["server_queue_ms"]
                    require(residual>=0,"invalid service time")
                    start=max(offered,heapq.heappop(slots))
                    end=start+residual
                    heapq.heappush(slots,end)
                    errors.append(abs(start-offered-r["server_queue_ms"]))
                    timely=r["correct"] and r["e2e_ms"]<=r["budget_ms"]
                    estimated=r["correct"] and end-origin<=r["budget_ms"]
                    credits+=timely
                    predicted+=estimated
                    misses+=timely!=estimated
        table.append(dict(order=mode,arrivals=len(errors),observed=credits,reconstructed=predicted,
                          changed_credit=misses,mean_abs_ms=round(mean(errors),4),
                          p95_abs_ms=round(percentile(errors,.95),4),max_abs_ms=round(max(errors),4)))
    return table


def fixture():
    """Use published step medians and compare to distinct reported batch medians."""
    cases=[]
    for rung, prefix, graphs, total in ((6,False,"off",661),(7,True,"off",606),(8,True,"fixed",435)):
        policy=Policy(8,1024,256,prefix,graphs)
        jobs=[Job(i,0,"reference",128,64,64,1_000_000,str(i),128) for i in range(8)]
        c=Cost()
        mem=Memory(policy,c)
        cache=Cache(policy.pages,prefix)
        mem.prepare(Counter(),[],cache)  # Published measurements exclude warmup.
        v=phase(policy,c,jobs,mem,cache,Counter(),[j.cache_key for j in jobs] if prefix else [])
        require(v["prefills"]==1 and v["eager"]+v["replay"]==63 and not v["capture_us"],
                "unexpected step count")
        modeled=v["elapsed"]/1000
        cases.append(dict(rung=rung,reported_ms=total,modeled_ms=modeled,
                          relative_error=round((modeled-total)/total,6)))
    return cases


def checks():
    return dict(cpu_sha=file_hash(FOUR),cpu_reconstruction=reconstruct(),
                external_source=LADDER,closed_batch=fixture(),gpu_measurements=None)


if __name__=="__main__":
    print(json.dumps(checks(),indent=2))
