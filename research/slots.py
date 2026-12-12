"""Vary active FIFO permits under one fixed CPU conversation plan."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import platform
import time

from reflow.models import Library, digest, private_dir, token
from reflow.server import Gateway, MAX_HEADER
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .audit import require, verify_phase
from .codex_pairs import MODEL, WEIGHTS, TreeRSS
from .frozen import snapshot, copy_snapshot
from .measure import distribution, identity, paired_interval
from .paired import MAX_RSS, MAX_DELAY, MAX_SAMPLE_GAP, CONTEXT, jobs, new_workload, phase

ROUNDS = 6
ORDER = ((2, True), (1, True), (1, False), (2, False))
WORKER = Path("reflow/bin/reflow-engine")
LIMITS = dict(version=2, max_rss=MAX_RSS, max_delay=MAX_DELAY, max_rss_gap=MAX_SAMPLE_GAP)


def ordering(i, plan=2, primed=False):
    require(plan in (2,4), "unsupported conversation plan")
    settings = tuple((n * (plan//2), reuse) for n,reuse in ORDER)
    if primed:
        settings = settings[:2]
    return settings[::-1] if i % 2 else settings


def workload(seed, reuse):
    work = jobs(seed, MODEL, reuse=reuse)
    for j in work:
        user = j["body"]["messages"][0]
        user["content"] = f"Capacity check {seed}. " + user["content"]
        # A late answer still earns zero. Observe it beyond the earlier
        # 30 s transport timeout, even if it waits for a free slot.
        j.update(socket_timeout_s=180, stream_timeout_s=180)
    return work


def sample(pid):
    meter = TreeRSS(os.getpid())
    meter.worker = pid
    return meter


async def serve(state, client_key, permits, work, primed=False):
    port, secret, pid, _ = state
    gateway = Gateway(MODEL, "magnitude", client_key, secret, port, permits, queue=8)
    phases = []
    async with await asyncio.start_server(gateway.handle, "127.0.0.1", 0, limit=MAX_HEADER) as listener:
        public = listener.sockets[0].getsockname()[1]
        for label in ("prime" if primed else "cold", "warm"):
            stats = vars(gateway.counters).copy()
            rec = await asyncio.to_thread(phase, label, work, pid, public, client_key, rss_factory=sample,
                                          serial=label=="prime")
            rec["counter_delta"] = {k:v-stats[k] for k,v in vars(gateway.counters).items()}
            phases.append(rec)
    return phases


def comparison(data):
    cfg = data[0]["configuration"]
    plan = cfg["plan_slots"]
    primed = cfg.get("history") == "serial"
    start_label = "prime" if primed else "cold"
    width = 1 + len(ordering(0,plan,primed))
    comparison_key = "one_minus_two" if plan == 2 else "two_minus_four"
    require(data[0]["id"] == identity(cfg) and cfg["rounds"] == ROUNDS and cfg["model"] == MODEL
            and cfg["weights"] == WEIGHTS and cfg["context"] == CONTEXT and cfg["limits"] == LIMITS
            and plan in (2,4) and cfg["queue"] == 8 and cfg["prefill"] == 256
            and cfg["tuning_seconds"] == 2 and data[-1] == {"verified_end": True}
            and len(data) == 3+width*ROUNDS and data[1]["calibrated"]["count"] > 0, "unverified sweep")
    observed = {k:{start_label:[],"warm":[]} for k in ordering(0,plan,primed)}
    used = set()
    errors = []
    for i in range(ROUNDS):
        draw, *runs = data[2+width*i:2+width*(i+1)]
        seed = draw["slot_draw"]
        require(draw["index"] == i and seed not in used and draw["tasks"] == workload(seed, True),
                "missing or altered task")
        used.add(seed)
        for key, run in zip(ordering(i,plan,primed), runs):
            slots, reuse = key
            work = workload(seed, reuse)
            require(run["trial"] == i and (run["permits"],run["reuse"]) == key
                    and run["workload"] == identity(work) and run["initial_cache"] == data[1]["calibrated"]
                    and run["worker"] == cfg["worker"], "invalid slot trial")
            if run["error"]:
                errors.append([i, slots, reuse, run["error"]])
            require([p["phase"] for p in run["phases"]] == [start_label,"warm"], "missing phase")
            for p in run["phases"]:
                if run["error"]:
                    require(not p["credited"] and p["arrivals"] == len(work) and p["failed"] == len(work)
                            and [r["id"] for r in p["rows"]] == [t["id"] for t in work]
                            and all(not r["correct"] and r["status"]=="unavailable" for r in p["rows"]),
                            "incorrect failure record")
                else:
                    verify_phase(p, work, dict(LIMITS, prompt_reuse=reuse))
                    require(p["counter_delta"]["rejected"] == p["rejected"] and all(
                        0 <= r["server_queue_ms"] <= r["e2e_ms"]+.1 for r in p["rows"]
                        if r["status"] == "complete"), "incorrect queue evidence")
                observed[key][p["phase"]].append(p)
    result = dict(hardware=cfg["hardware"], calibration_s=data[1]["seconds"], errors=errors,
                  metrics={}, gain_claim=False, payback=None)
    result[comparison_key] = {}
    for (slots, reuse), runs in observed.items():
        mode = "reuse" if reuse else "disabled"
        for label, phases in runs.items():
            rows = [r for p in phases for r in p["rows"]]
            key = f"{mode}-{slots}-{label}"
            result["metrics"][key] = dict(
                **{k:sum(p.get(k,0) for p in phases) for k in
                   ("arrivals","correct","credited","failed","rejected","late","eligible")},
                timeouts=sum(r["status"] == "TimeoutError" for r in rows),
                first_ms=distribution(r.get("first_ms") for r in rows),
                queue_ms=distribution(r.get("server_queue_ms") for r in rows),
                latency_ms=distribution(r.get("e2e_ms") for r in rows),
                events_ms=distribution(g for r in rows for g in r.get("stream_gaps_ms",[])),
                tokens_s=distribution(p.get("output_tokens_s") for p in phases),
                tasks_s=distribution(p.get("completed_s") for p in phases),
                credits_s=distribution(p.get("goodput_s") for p in phases),
                rss=distribution(p.get("peak_rss") for p in phases),
                wake_ms=distribution(p.get("host_ms",{}).get("p99") for p in phases))
            if slots == plan // 2:
                base = observed[plan,reuse][label]
                delta = [a["credited"]-b["credited"] for a,b in zip(phases,base)]
                pairs = [(x,y) for a,b in zip(phases,base) for x,y in zip(a["rows"],b["rows"])]
                def equal(k):
                    return sum(x.get(k) is not None and x[k]==y.get(k) for x,y in pairs)
                result[comparison_key][mode+"-"+label] = dict(
                    delta=delta, paired_95=paired_interval(delta), identical_outputs=equal("output_hash"),
                    lost_correct=sum(y["correct"] and not x["correct"] for x,y in pairs),
                    gained_correct=sum(x["correct"] and not y["correct"] for x,y in pairs),
                    matched_input_counts=equal("input_tokens"), matched_hits=equal("cached_tokens"))
    if primed:
        # Report every round. Never discard a pair for unequal realized hits.
        result["history"] = []
        for i in range(ROUNDS):
            checks = {}
            for label in ("prime","warm"):
                a,b = (observed[n,True][label][i] for n in (plan//2,plan))
                pairs = list(zip(a["rows"],b["rows"]))
                checks[label] = dict(both_eligible=a["eligible"] and b["eligible"],
                    equal_inputs_and_hits=all(x.get(k) is not None and x[k]==y.get(k)
                                               for x,y in pairs for k in ("input_tokens","cached_tokens")),
                    equal_outputs=all(x.get("output_hash") and x["output_hash"]==y.get("output_hash")
                                      for x,y in pairs))
            result["history"].append(checks)
    return result


def experiment(home, output, plan, primed=False):
    if not isolation() or Library(home).load(MODEL)["sha256"] != WEIGHTS:
        raise ValueError("disconnected 4B worker required")
    workspace = home / "slots"
    workspace.mkdir(mode=0o700)
    client = token(private_dir(workspace/"client"))
    cache = private_dir(workspace / "calibration")
    cfg = dict(revision=os.environ.get("REFLOW_REVISION"), hardware=cpu_name(), cpus=os.cpu_count(),
               kernel=platform.release(), model=MODEL, weights=WEIGHTS, worker=digest(WORKER), device="cpu",
               rounds=ROUNDS, context=CONTEXT, prefill=256, queue=8, plan_slots=plan, tuning_seconds=2,
               limits=LIMITS, vram=None, filesystem="uncontrolled", cold="after readiness",
               history="serial" if primed else "burst")
    with output.open("x") as stream:
        def emit(v):
            print(json.dumps(v, separators=(",", ":"), allow_nan=False), file=stream, flush=True)
            os.fsync(stream.fileno())
        emit(dict(configuration=cfg, id=identity(cfg)))
        begin = time.perf_counter()
        with server(home, MODEL, "reflow", CONTEXT, plan, tuning=2, exact_cache=cache):
            pass
        original = snapshot(cache)
        emit(dict(calibrated=original, seconds=time.perf_counter()-begin))
        used = set()
        for i in range(ROUNDS):
            seed, _ = new_workload(MODEL, used)
            emit(dict(index=i, slot_draw=seed, tasks=workload(seed, True)))
            for slots, reuse in ordering(i,plan,primed):
                work = workload(seed, reuse)
                local = copy_snapshot(cache, workspace / f"slot-{i}-{slots}-{reuse}", original)
                begin = time.perf_counter()
                failure = startup = None
                try:
                    with server(home, MODEL, "reflow", CONTEXT, plan, tuning=2, exact_cache=local) as state:
                        startup = state[3]
                        phases = asyncio.run(serve(state, client, slots, work, primed))
                except Exception as exc:
                    failure = type(exc).__name__
                    phases = [dict(phase=s, arrivals=len(work), failed=len(work), credited=0, correct=0,
                                   eligible=False, rows=[dict(id=t["id"], correct=False, status="unavailable",
                                                              budget_ms=t["budget_ms"]) for t in work])
                              for s in ("prime" if primed else "cold","warm")]
                emit(dict(trial=i, permits=slots, reuse=reuse, worker=digest(WORKER), initial_cache=original,
                          final_cache=snapshot(local), workload=identity(work), startup_s=startup, phases=phases,
                          error=failure, total_s=time.perf_counter()-begin))
                print("slots",i,slots,reuse,failure,[p["credited"] for p in phases],flush=True)
        emit(dict(verified_end=isolation() and digest(WORKER)==cfg["worker"] and snapshot(cache)==original
                  and Library(home).load(MODEL)["sha256"]==WEIGHTS))
    report = comparison(list(map(json.loads, output.read_bytes().splitlines())))
    output.with_suffix(".summary.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plan",type=int, choices=(2,4), default=2)
    parser.add_argument("--prime",action="store_true")
    args = parser.parse_args()
    experiment(private_dir(args.home.resolve()), args.output, args.plan, args.prime)
