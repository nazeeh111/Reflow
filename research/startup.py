"""Same-host kernel search comparison. Costs start before clocked model load."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import secrets

from reflow.models import CATALOG, Library, digest, private_dir
from .audit import require, verify_phase
from tools.live import cpu_name, server, get
from tools.offline_codex import isolation
from .measure import distribution, identity, paired_interval, Pulse
from .memory import snapshot
from .paired import CLOCK, CONTEXT, MAX_RSS, MAX_DELAY, MAX_SAMPLE_GAP, RSS, SLOTS, jobs, phase

VARIANTS = (("stock", 60), ("reflow", 60), ("reflow", 2), ("stock", 2))
REPEATS = 5
COLD_ALLOWANCE = 120_000  # ms of additional cold-start budget, identical on all arms


def schedule(seed, model, cold):
    items = jobs(seed, model)
    for task in items:
        message = task["body"]["messages"][0]
        message["content"] = f"Report {seed:016x}. " + message["content"]
        task["budget_ms"] += COLD_ALLOWANCE if cold else 0
    return items


def plan(i):
    # Rotate the starting point and reverse order. Keep all four arms serial.
    group = VARIANTS[::(-1 if i % 2 else 1)]
    shift = (i // 2) % len(group)
    return group[shift:] + group[:shift]


def gate(cold, monitor, pulse):
    resource = dict(**monitor.coverage(), peak_rss=max((v for _, v in monitor.values), default=0),
                    host_ms=distribution(pulse.delay))
    if not (resource["rss_complete"] and 0 < resource["peak_rss"] <= MAX_RSS
            and resource["host_ms"]["p99"] is not None and resource["host_ms"]["p99"] <= MAX_DELAY):
        cold.update(eligible=False, credited=0, goodput_s=0)
    return resource


def run_arm(home, name, index, seed, mode, budget):
    # Never reuse a calibration directory across budgets, weights or rounds.
    cache = home / f"startup-{index}-{mode}-{budget}"
    cache.mkdir(mode=0o700)
    observed, peak, readings, startup, failure = [], None, [], None, None
    results = []
    begin = CLOCK()
    try:
        with ExitStack() as initial:
            delay = initial.enter_context(Pulse())
            def monitor(pid):
                observed.append(initial.enter_context(RSS(pid)))
            with server(home, name, mode, CONTEXT, 1, 256, tuning=budget, cache_root=cache,
                        on_started=monitor) as (port, key, pid, ready):
                startup = {"process_to_ready_s": ready, "arrival_to_ready_s": CLOCK()-begin}
                # Keep the startup sampler running into the cold phase to
                # cover handoff gaps. Both samplers use the same RSS source.
                cold = phase("cold", schedule(seed, name, True), pid, port, key, arrival=begin)
                initial.close()
                peak = gate(cold, observed[0], delay)
                results.append(cold)
                readings.append(snapshot(get, port, key))
                warm = phase("warm", schedule(seed, name, False), pid, port, key)
                readings.append(snapshot(get, port, key))
                results.append(warm)
    except Exception as exc:
        failure = type(exc).__name__
        for label in ("cold", "warm")[len(results):]:
            batch = schedule(seed, name, label == "cold")
            results.append(dict(phase=label, eligible=False, credited=0, correct=0,
                                rejected=0, failed=len(batch), arrivals=len(batch),
                                rows=[dict(id=x["id"], status="worker_failure", budget_ms=x["budget_ms"],
                                           e2e_ms=None, correct=False) for x in batch]))
    return dict(index=index, stage="startup", mode=mode, budget=budget, setup=startup, phases=results,
                startup_and_cold=peak, snapshot=readings, cost_s=CLOCK()-begin, error=failure)


def analyze(data):
    config = data[0]["configuration"]
    if (data[0]["id"] != identity(config) or not data[-1].get("verified_end")
            or config["repeats"] != REPEATS or config["cold_allowance_ms"] != COLD_ALLOWANCE):
        raise ValueError("unverified ledger")
    require(config["variants"] == list(map(list, VARIANTS)) and config["weights"] == CATALOG[config["model"]]["sha256"]
            and config["context"] == CONTEXT and config["slots"] == 1 and config["prefill"] == 256
            and config["arrivals"] == SLOTS and config["max_rss"] == MAX_RSS and config["host_p99"] == MAX_DELAY
            and config["max_gap"] == MAX_SAMPLE_GAP and config["kernel_cache"] == "empty per trial"
            and len(set(config["binary_hashes"])) == 2 and len(data) == REPEATS*(1+len(VARIANTS))+2
            and all("startup_seed" in data[1+5*i] for i in range(REPEATS)), "unmatched launch manifest")
    limits = dict(version=2, max_rss=MAX_RSS, max_delay=MAX_DELAY, max_rss_gap=MAX_SAMPLE_GAP)
    groups = {arm: [] for arm in VARIANTS}
    trials = [x for x in data if x.get("stage") == "startup"]
    if [(x["index"], x["mode"], x["budget"]) for x in trials] != [
            (i, *arm) for i in range(REPEATS) for arm in plan(i)]:
        raise ValueError("incomplete or reordered pairs")
    draws = [x for x in data if "startup_seed" in x]
    if len(set(x["startup_seed"] for x in draws)) != len(draws) or len(draws) != REPEATS:
        raise ValueError("missing or duplicate trials")
    for tr in trials:
        draw = draws[tr["index"]]
        if [x["phase"] for x in tr["phases"]] != ["cold", "warm"]:
            raise ValueError("missing phase")
        for obs in tr["phases"]:
            tasks = schedule(draw["startup_seed"], config["model"], obs["phase"] == "cold")
            if (draw[obs["phase"]] != tasks or len(obs["rows"]) != len(tasks)
                    or [(x["id"], x["budget_ms"]) for x in obs["rows"]] !=
                       [(j["id"], j["budget_ms"]) for j in tasks]):
                raise ValueError("arrivals or budgets changed")
            if tr["error"] and all(x["status"] == "worker_failure" for x in obs["rows"]):
                require(not obs["eligible"] and not obs["credited"] and not obs["correct"]
                        and obs["failed"] == len(tasks) and not any(x["correct"] for x in obs["rows"]),
                        "credit on a failed launch")
                continue
            initial = tr["startup_and_cold"] if obs["phase"] == "cold" else None
            if obs["phase"] == "cold":
                require(initial and 0 < tr["setup"]["process_to_ready_s"] <= tr["setup"]["arrival_to_ready_s"],
                        "missing startup samples")
                ready = tr["setup"]["arrival_to_ready_s"]*1000
                require(all(x["dispatch_wait_ms"] + j["at_ms"] + .01 >= ready
                            for x, j in zip(obs["rows"], tasks)), "load excluded from arrival clock")
            verify_phase(obs, tasks, limits, launch=initial)
        groups[tr["mode"], tr["budget"]].append(tr)
    def name(arm):
        return f"{arm[0]}-{arm[1]}"
    result = dict(config=data[0]["id"], groups={}, pairs={}, gain_claim=False, payback=None)
    for arm, trials in groups.items():
        values = dict(setup_s=distribution((x["setup"] or {}).get("arrival_to_ready_s") for x in trials),
                      startup_and_cold_peak_rss=distribution((x["startup_and_cold"] or {}).get("peak_rss")
                                                            for x in trials),
                      errors=sum(bool(x["error"]) for x in trials))
        for p, label in enumerate(("cold", "warm")):
            phases = [x["phases"][p] for x in trials]
            rows = [r for x in phases for r in x["rows"]]
            values[label] = dict(tasks=len(rows), credited=sum(x["credited"] for x in phases),
                                 correct=sum(x["correct"] for x in phases),
                                 rejected=sum(x["rejected"] for x in phases),
                                 late=sum(x.get("late",0) for x in phases),
                                 failures=sum(x["failed"] for x in phases),
                                 tokens_s=distribution(x.get("output_tokens_s") for x in phases),
                                 rss=distribution(x.get("peak_rss") for x in phases),
                                 wake_p99_ms=distribution(x.get("host_ms",{}).get("p99") for x in phases),
                                 events_ms=distribution(d for x in rows for d in x.get("stream_gaps_ms",[])),
                                 eligible=sum(x["eligible"] for x in phases),
                                 ttft_ms=distribution(x.get("first_ms") for x in rows),
                                 e2e_ms=distribution(x["e2e_ms"] for x in rows),
                                 dispatch_ms=distribution(x.get("dispatch_wait_ms") for x in rows),
                                 throughput=distribution(x.get("completed_s") for x in phases),
                                 goodput=distribution(x.get("goodput_s") for x in phases))
        result["groups"][name(arm)] = values
    for a, b in ((VARIANTS[0], VARIANTS[1]), (VARIANTS[3], VARIANTS[2]),
                 (VARIANTS[0], VARIANTS[3]), (VARIANTS[1], VARIANTS[2])):
        setup = [x["setup"]["arrival_to_ready_s"] - y["setup"]["arrival_to_ready_s"]
                 for x, y in zip(groups[a], groups[b]) if x["setup"] and y["setup"]]
        pair = dict(seconds_saved=setup, paired_95_s=paired_interval(setup) if len(setup) == REPEATS else None)
        for i, label in enumerate(("cold", "warm")):
            phases = [(x["phases"][i], y["phases"][i]) for x, y in zip(groups[a], groups[b])]
            delta = [y["credited"] - x["credited"] for x, y in phases]
            rows = [(j, k) for x, y in phases for j, k in zip(x["rows"], y["rows"])]
            pair[label] = dict(credited_changes=delta, paired_95=paired_interval(delta),
                               lost_correct=sum(j["correct"] and not k["correct"] for j, k in rows),
                               gained_correct=sum(k["correct"] and not j["correct"] for j, k in rows),
                               matched_hits=sum(j.get("cached_tokens") is not None and
                                                j.get("cached_tokens") == k.get("cached_tokens") for j,k in rows),
                               same_outputs=sum(j.get("output_hash") is not None and
                                                j.get("output_hash") == k.get("output_hash") for j, k in rows),
                               matched_inputs=sum(j.get("input_tokens") is not None and
                                                  j.get("input_tokens") == k.get("input_tokens") for j, k in rows),
                               eligible=all(x["eligible"] and y["eligible"] for x, y in phases))
        result["pairs"][name(a) + " to " + name(b)] = pair
    return result


def experiment(name, home, output):
    if not isolation():
        raise ValueError("isolated Linux namespace required")
    home = private_dir(home.resolve())
    info = Library(home).load(name)
    if info["engine"] != "magnitude":
        raise ValueError("Magnitude-compatible pin required")
    workers = [Path("build/stock-magnitude-engine"), Path("reflow/bin/reflow-engine")]
    config = dict(variants=VARIANTS, repeats=REPEATS, weights=info["sha256"], model=name, context=CONTEXT,
                  binary_hashes=list(map(digest, workers)), slots=1, prefill=256, arrivals=SLOTS,
                  host=cpu_name(), cpus=os.cpu_count(), kernel=platform.release(), vram=None,
                  max_rss=MAX_RSS, max_gap=MAX_SAMPLE_GAP, host_p99=MAX_DELAY,
                  kernel_cache="empty per trial", filesystem="uncontrolled",
                  cold_allowance_ms=COLD_ALLOWANCE, revision=os.environ.get("REFLOW_REVISION"))
    with output.open("x") as f:
        def emit(rec):
            print(json.dumps(rec, separators=(",", ":"), allow_nan=False), file=f, flush=True)
        emit(dict(configuration=config, id=identity(config)))
        os.fsync(f.fileno())
        seen = set()
        for i in range(REPEATS):
            while True:
                seed = secrets.randbits(63)
                batch = schedule(seed, name, False)
                if seed not in seen and len({identity(x["body"]) for x in batch}) == len(batch):
                    seen.add(seed)
                    break
            emit(dict(startup_seed=seed, cold=schedule(seed, name, True), warm=batch))
            for mode, budget in plan(i):
                record = run_arm(home, name, i, seed, mode, budget)
                emit(record)
                print(i, mode, budget, record["setup"], [x["credited"] for x in record["phases"]], flush=True)
        emit(dict(verified_end=isolation() and list(map(digest, workers)) == config["binary_hashes"]
                  and Library(home).load(name)["sha256"] == config["weights"]))
    result = analyze(list(map(json.loads, output.read_text().splitlines())))
    output.with_suffix(".summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("name")
    ap.add_argument("--home", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args()
    experiment(args.name, args.home, args.output)
