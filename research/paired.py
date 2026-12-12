"""Isolated x86 Linux direct-serving experiment. Never downloads a model."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import platform
import secrets
import statistics
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path

from reflow.models import Library, digest
from tools.live import DIRECT_TUNING_SECONDS, server, cpu_name, get
from .memory import snapshot
from tools.offline_codex import isolation
from .measure import Pulse, distribution, identity, file_hash, paired_interval
from .nvidia import trace, request, group_rss
from .direct_integrity import check_direct

CLOCK = time.perf_counter
MAX_RSS = 6 << 30
MAX_DELAY = 50
MAX_SAMPLE_GAP = .250
SLOTS = 4
CONTEXT = 4096


@dataclass(frozen=True)
class Setup:
    mode: str
    prefill: int
    slots: int
    threads: int | None

    @property
    def name(self):
        return f"{self.mode}-{self.prefill}-c{self.slots}-t{self.threads or 'auto'}"


def jobs(seed, name, *, reuse=True):
    batch = trace(seed, SLOTS)
    for job in batch:
        job["body"]["model"] = name
        job["body"]["cache_prompt"] = reuse
        job["body"]["enable_thinking"] = False
        job["budget_ms"] = 18000 if job["mode"] == "tools" else 12000
    return batch


def new_workload(name, seen):
    """Draw after freeze, excluding all previously used request bodies."""
    for _ in range(10000):
        seed = secrets.randbits(63)
        work = jobs(seed, name)
        bodies = {identity(j["body"]) for j in work}
        if len(bodies) == len(work) and seen.isdisjoint(bodies):
            seen.update(bodies)
            return seed, work
    raise RuntimeError("held-out input space exhausted")


class RSS:
    def __init__(self, pid):
        self.pid = pid
        self.values = []
        self.error = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def sample(self):
        if self.error:
            return  # a later sample cannot establish coverage or overwrite the first fault
        try:
            value = group_rss(self.pid)
            self.values.append((CLOCK(), value))
            if value <= 0:
                self.error = "lost process group"
        except Exception as exc:
            self.error = type(exc).__name__

    def run(self):
        while not self.stop.wait(.05):
            self.sample()
            if self.error:
                return

    def __enter__(self):
        self.sample()
        self.thread.start()
        return self

    def __exit__(self, *args):
        if not self.thread.is_alive() and not self.error:
            self.error = "sampler stopped early"
        self.stop.set()
        self.thread.join(timeout=3)
        if self.thread.is_alive():
            self.error = self.error or "sampler stalled"
        self.sample()

    def coverage(self):
        gap = max((b[0]-a[0] for a, b in zip(self.values, self.values[1:])), default=None)
        complete = bool(not self.error and gap is not None and gap <= MAX_SAMPLE_GAP
                        and all(n > 0 for _, n in self.values))
        return {"rss_samples": len(self.values), "max_rss_gap_s": gap,
                "sampler_error": self.error, "rss_complete": complete}


def phase(label, work, pid, port, key, arrival=None, *, rss_factory=RSS, serial=False):
    with Pulse() as pulse, rss_factory(pid) as rss:
        ready = CLOCK()
        origin = arrival if arrival is not None else ready
        if serial:
            # A common, measured priming sequence. The next request arrives
            # only after its predecessor has completed. The burst stays intact.
            rows = []
            for task in work:
                now = CLOCK()
                rows.append(request(port,key,dict(task, at_ms=0),now,now))
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(work)) as pool:
                rows = list(pool.map(lambda w: request(port, key, w, origin, ready), work))
        elapsed = CLOCK()-origin
    delay = distribution(pulse.delay)
    peak = max((v for _, v in rss.values), default=0)
    coverage = rss.coverage()
    valid = (0 < peak <= MAX_RSS and delay["p99"] is not None and delay["p99"] <= MAX_DELAY
             and len(rows) == len(work) and coverage["rss_complete"])
    output = [r["output_tokens"] for r in rows]
    timely = sum(r["correct"] and r["e2e_ms"] <= r["budget_ms"] for r in rows)
    return dict(phase=label, elapsed_s=elapsed, rows=rows, host_ms=delay, peak_rss=peak,
                **coverage, vram=None, eligible=valid, arrivals=len(work),
                rejected=sum(r["status"] == "rejected" for r in rows), failed=sum(not r["correct"] for r in rows),
                late=sum(r["e2e_ms"] > r["budget_ms"] for r in rows),
                correct=sum(r["correct"] for r in rows), on_time=timely, credited=timely if valid else 0,
                ttft_ms=distribution(r["first_ms"] for r in rows),
                dispatch_queue_ms=distribution(r["dispatch_wait_ms"] for r in rows),
                reported_queue_ms=distribution(r.get("native_queue_ms") for r in rows),
                e2e_ms=distribution(r["e2e_ms"] for r in rows),
                event_intervals_ms=distribution(x for r in rows for x in r["stream_gaps_ms"]),
                completed_s=sum(r["status"] == "complete" for r in rows)/elapsed,
                goodput_s=timely/elapsed if valid else 0,
                output_tokens_s=sum(output)/elapsed if all(type(x) is int for x in output) else None)


def pair(home, name, arm, work, stage, index, *, exact_cache=None):
    phases, issue, startup = [], None, None
    launch = CLOCK()
    readings = []
    try:
        with server(home, name, arm.mode, CONTEXT, arm.slots, arm.prefill, arm.threads,
                    tuning=DIRECT_TUNING_SECONDS, exact_cache=exact_cache) as state:
            port, key, pid, startup = state
            readings.append(snapshot(get, port, key))
            for label in ("cold", "warm"):
                item = phase(label, work, pid, port, key)
                phases.append(item)
                readings.append(snapshot(get, port, key))
    except Exception as exc:
        issue = type(exc).__name__
        for label in ("cold", "warm")[len(phases):]:
            rows = [dict(id=j["id"], status="worker_error", correct=False,
                         budget_ms=j["budget_ms"], e2e_ms=(CLOCK()-launch)*1000) for j in work]
            phases.append(dict(phase=label, eligible=False, credited=0, on_time=0, failed=len(work),
                               arrivals=len(work), correct=0, rejected=0, rows=rows))
    return dict(stage=stage, index=index, name=arm.name, settings=asdict(arm), startup_s=startup,
                phases=phases, memory=readings, cost_s=CLOCK()-launch, failure=issue, workload_id=identity(work))


def score(pairs):
    phases = [p for trial in pairs for p in trial["phases"]]
    if not phases or any(r["failure"] for r in pairs) or not all(p["eligible"] for p in phases):
        return None
    # Ties go to preserved quality, then runtime with all work included.
    return sum(p["credited"] for p in phases), sum(p["correct"] for p in phases), -sum(p["elapsed_s"] for p in phases)


def rank(arms, trials):
    candidates = []
    for arm in arms:
        group = [tr for tr in trials if tr["name"] == arm.name]
        points = score(group)
        if points is not None:
            candidates.append((points, arm))
    return max(candidates, key=lambda x: x[0])[1] if candidates else None


def analysis(data):
    """Full recomputation from a single verified result stream."""
    config = data[0]["configuration"]
    if data[0]["id"] != identity(config) or not data[-1].get("verified_end"):
        raise ValueError("missing identity or end record")
    frozen = next(x for x in data if "finalists" in x)
    rounds = config["rounds"]
    arms = frozen["finalists"]
    work = [r for r in data if "held_out" in r]
    tests = [r for r in data if r.get("stage") == "test"]
    expected = [(i, name) for i in range(rounds) for name in arms[::(-1 if i%2 else 1)]]
    if ([(t["index"], t["name"]) for t in tests] != expected or len(work) != rounds
            or len(set(arms)) != len(arms) or len(arms) < 2):
        raise ValueError("incomplete pairing")
    groups = {a: [] for a in arms}
    seen = {identity(j["body"]) for r in data if "tune_seed" in r for j in r["jobs"]}
    for batch in work:
        bodies = {identity(j["body"]) for j in batch["jobs"]}
        if len(bodies) != len(batch["jobs"]) or not seen.isdisjoint(bodies):
            raise ValueError("duplicate held-out input")
        seen.update(bodies)
    for row in tests:
        tasks = work[row["index"]]["jobs"]
        if identity(tasks) != row["workload_id"] or tasks != jobs(
                work[row["index"]]["held_out"], config["model"], reuse=config.get("prompt_reuse", True)):
            raise ValueError("unmatched requests")
        if [p["phase"] for p in row["phases"]] != ["cold", "warm"]:
            raise ValueError("missing state")
        for p in row["phases"]:
            if [x["id"] for x in p["rows"]] != [j["id"] for j in tasks]:
                raise ValueError("lost arrivals")
            if any(r["budget_ms"] != j["budget_ms"] for j, r in zip(tasks, p["rows"])):
                raise ValueError("deadline mismatch")
            eligible = bool(not row["failure"] and 0 < p.get("peak_rss", 0) <= config["max_rss"]
                            and p.get("rss_complete") and not p.get("sampler_error")
                            and p.get("max_rss_gap_s") is not None and p["max_rss_gap_s"] <= config["max_rss_gap"]
                            and p.get("host_ms", {}).get("p99") is not None
                            and p["host_ms"]["p99"] <= config["max_delay"])
            credited = sum(r["status"] == "complete" and r["correct"] and r["e2e_ms"] <= r["budget_ms"]
                           for r in p["rows"]) if eligible else 0
            if p["credited"] != credited or p["correct"] != sum(r["correct"] for r in p["rows"]):
                raise ValueError("score mismatch")
        groups[row["name"]].append(row)
    checks = [r for r in data if "direct_integrity" in r]
    integrity = ([r["direct_integrity"] for r in checks] == arms
                 and all(r["passed"] and len(r["results"]) == 6 and all(x["passed"] for x in r["results"])
                         for r in checks))
    result = dict(trials=rounds, denominator_per_phase=sum(len(w["jobs"]) for w in work),
                  integrity_qualified=integrity,
                  baseline=arms[0], tuning_s=frozen["tuning_seconds"], timing={}, gain_claim=False)
    for label in ("cold", "warm"):
        result["timing"][label] = {}
        p = 0 if label == "cold" else 1
        reference = [r["phases"][p] for r in groups[arms[0]]]
        for key in arms:
            trials = [r["phases"][p] for r in groups[key]]
            deltas = [a["credited"] - b["credited"] for a, b in zip(trials, reference)]
            matches = [(r, other) for a, b in zip(trials, reference) for r, other in zip(a["rows"], b["rows"])]
            same = all(r.get("output_hash") is not None and r.get("output_hash") == other.get("output_hash")
                       for r, other in matches)
            equivalent_input = all(r.get("input_tokens") == t.get("input_tokens") and
                                   r.get("input_tokens") is not None for r, t in matches)
            same_cache = all(r.get("cached_tokens") is not None and
                             r.get("cached_tokens") == t.get("cached_tokens") for r, t in matches)
            lost = sum(t["correct"] and not r["correct"] for r, t in matches)
            valid = all(a["eligible"] for a in trials + reference)
            savings = [b["elapsed_s"]-a["elapsed_s"] for a, b in zip(trials, reference)] if valid else []
            interval = paired_interval(deltas)
            # No transition is promoted from a small study on a shared runner.
            payback = None
            if (integrity and valid and same and equivalent_input and same_cache and min(deltas) > 0
                    and min(savings) > 0 and interval and interval[0] > 0):
                payback = frozen["tuning_seconds"] / statistics.mean(savings)
            rows = [r for a in trials for r in a["rows"]]
            result["timing"][label][key] = dict(
                correct=sum(t["correct"] for t in trials), credited=sum(t["credited"] for t in trials),
                failed=sum(t["failed"] for t in trials), rejected=sum(t["rejected"] for t in trials),
                valid_phases=sum(t["eligible"] for t in trials), late=sum(t.get("late", 0) for t in trials),
                lost_correct=lost, equal_text_and_arguments=same, equal_input_counts=equivalent_input,
                same_reported_cached_tokens=same_cache,
                prompt_tokens_total=sum(r.get("input_tokens") or 0 for r in rows),
                cached_tokens_total=sum(r.get("cached_tokens") or 0 for r in rows),
                queue_observations=sum(r.get("server_queue_ms") is not None for r in rows),
                deltas=deltas, paired_95=interval, payback_workloads=payback,
                load_s=distribution(t["startup_s"] for t in groups[key]),
                ttft_ms=distribution(r.get("first_ms") for r in rows),
                queue_to_progress_ms=distribution(r.get("native_queue_ms") for r in rows),
                ttft_less_prompt_ms=distribution(r.get("ttft_less_prompt_ms") for r in rows),
                prompt_ms=distribution(r.get("timings", {}).get("prompt_ms") for r in rows),
                predicted_ms=distribution(r.get("timings", {}).get("predicted_ms") for r in rows),
                hit_tokens=distribution(r.get("cached_tokens") for r in rows),
                client_wait_ms=distribution(r.get("dispatch_wait_ms") for r in rows),
                e2e_ms=distribution(r["e2e_ms"] for r in rows),
                stream_gaps_ms=distribution(dt for r in rows for dt in r.get("stream_gaps_ms", [])),
                rss_bytes=distribution(t.get("peak_rss") for t in trials),
                host_p99_ms=distribution(t.get("host_ms", {}).get("p99") for t in trials),
                output_tokens_s=distribution(t.get("output_tokens_s") for t in trials),
                completed_s=distribution(t.get("completed_s") for t in trials),
                correct_on_time_s=distribution(t.get("goodput_s") for t in trials))
    result["matched_pairs"] = {}
    for comparison, (base, candidate) in frozen["comparisons"].items():
        by_phase = {}
        for i, stage in enumerate(("cold", "warm")):
            a = [r["phases"][i] for r in groups[base]]
            b = [r["phases"][i] for r in groups[candidate]]
            delta = [y["credited"] - x["credited"] for x, y in zip(a, b)]
            rows = [(x, y) for ref, new in zip(a, b) for x, y in zip(ref["rows"], new["rows"])]
            by_phase[stage] = dict(
                credited_deltas=delta, paired_95=paired_interval(delta),
                all_eligible=all(t["eligible"] for t in a+b),
                lost_correct=sum(x["correct"] and not y["correct"] for x, y in rows),
                output_matches=sum(x.get("output_hash") is not None and
                                   x.get("output_hash") == y.get("output_hash") for x, y in rows),
                identical_input_counts=sum(x.get("input_tokens") is not None and
                                           x.get("input_tokens") == y.get("input_tokens") for x, y in rows),
                same_cached_tokens=sum(x.get("cached_tokens") is not None and
                                       x.get("cached_tokens") == y.get("cached_tokens") for x, y in rows),
                gained_correct=sum(not x["correct"] and y["correct"] for x, y in rows),
                denominator=len(rows))
        result["matched_pairs"][comparison] = dict(baseline=base, candidate=candidate, **by_phase)
    return result


def experiment(args):
    if not isolation():
        raise RuntimeError("run in loopback-only Linux namespace")
    home = args.home.resolve()
    info = Library(home).load(args.model)
    if info["engine"] != "magnitude":
        raise ValueError("requires canonical-engine GGUF")
    stock = [Setup("stock", cap, 1, None) for cap in (128, 256, 512)]
    candidates = [Setup("reflow", cap, slots, threads)
                  for cap, slots, threads in ((128, 1, 1), (256, 1, None), (256, SLOTS, 2))]
    bins = [Path("build/stock-magnitude-engine"), Path("reflow/bin/reflow-engine")]
    meta = dict(version=1, pin=json.loads(Path("runtime/lock.json").read_text())["magnitude"]["commit"],
                weights=info["sha256"], binary_hashes=[digest(b) for b in bins],
                revision=os.environ.get("REFLOW_REVISION"), model=args.model,
                context=CONTEXT, arrivals_per_wave=SLOTS, max_rss=MAX_RSS, max_delay=MAX_DELAY,
                max_rss_gap=MAX_SAMPLE_GAP, tuning_budget_s=DIRECT_TUNING_SECONDS,
                hardware=cpu_name(), cpus=os.cpu_count(), kernel=platform.release(), vram=None,
                threads="workers are chosen during tuning", rounds=args.rounds,
                tuning_rounds=2, configurations=[asdict(a) for a in stock+candidates],
                kernel_cache="separate per setting, populated in tuning", filesystem="uncontrolled",
                scope="prompt-cold after readiness, warm follows same trace, startup separate",
                source={x: file_hash(Path("research")/(x+".py")) for x in
                        ("paired", "nvidia", "protocols", "measure", "direct_integrity", "memory")},
                launch_source={str(path): file_hash(path) for path in
                               map(Path, ("tools/live.py", "reflow/engine.py", "reflow/client.py"))})
    with args.output.open("x") as f:
        def emit(value):
            print(json.dumps(value, separators=(",", ":"), allow_nan=False), file=f, flush=True)
            if "phases" in value:
                print(value["stage"], value["index"], value["name"],
                      [(p["correct"], p["credited"]) for p in value["phases"]], flush=True)
        emit(dict(configuration=meta, id=identity(meta)))
        tuning = []
        seen = set()
        for i in range(2):
            work = jobs(3100+i, args.model)
            seen.update(identity(j["body"]) for j in work)
            emit(dict(tune_seed=3100+i, jobs=work))
            order = [x for both in zip(stock, candidates) for x in both]
            for setup in order[::(-1 if i else 1)]:
                result = pair(home, args.model, setup, work, "tune", i)
                emit(result)
                tuning.append(result)
        winners = [rank(group, tuning) for group in (stock, candidates)]
        if None in winners:
            emit({"error": "no eligible configuration", "promotion": False})
            raise RuntimeError("no eligible configuration, tuning failures retained")
        # Include the simplest matched pair independently of what tuning selected.
        finalists = list(dict.fromkeys([*winners, stock[1], candidates[1]]))
        emit({"finalists": [a.name for a in finalists], "tuning_seconds": sum(t["cost_s"] for t in tuning),
              "comparisons": {"selected": [a.name for a in winners],
                              "fixed": [stock[1].name, candidates[1].name]}})
        os.fsync(f.fileno())
        for arm in finalists:
            check = check_direct(home, args.model, arm, CONTEXT)
            emit(check)
            if any(row.get("expected") and row["expected"] != row["actual"] for row in check["results"]):
                raise RuntimeError("output changed after cancellation, refusing to continue")
        for i in range(args.rounds):
            seed, work = new_workload(args.model, seen)
            emit({"held_out": seed, "jobs": work})
            for arm in finalists[::(-1 if i%2 else 1)]:
                emit(pair(home, args.model, arm, work, "test", i))
        stable = (isolation() and Library(home).load(args.model)["sha256"] == meta["weights"]
                  and [digest(b) for b in bins] == meta["binary_hashes"])
        emit(dict(verified_end=stable))
    report = analysis(list(map(json.loads, args.output.read_text().splitlines())))
    args.output.with_suffix(".summary.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=5)
    options = parser.parse_args()
    if options.rounds < 5:
        parser.error("use at least five pairs")
    experiment(options)
