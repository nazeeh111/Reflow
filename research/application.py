"""Recompute application queue, fit and disconnected agent outcomes."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from reflow.models import CATALOG
from .audit import require, verify_phase
from .measure import distribution, identity, paired_interval
from .paired import jobs, MAX_DELAY, MAX_RSS, MAX_SAMPLE_GAP

CODEX = "601d7a778446c76f8d1df3521d5a72b4a302fd758785f07d533e6ae185230b40"


def product(data):
    config = data[0]["configuration"]
    require(identity(config) == data[0]["id"] and data[-1] == {"verified_end": True}, "incomplete product run")
    plan = config["preflight"]
    workload = plan["workload"]
    require(plan["kind"] == "estimate" and not plan["calibration"]
            and CATALOG[config["model"]]["sha256"] == plan["sha256"] == config["weight"]
            and workload["context"] == 4096 and workload["concurrency"] == 2, "preflight mismatch")
    startup = data[1]
    calibration = startup["calibration"]
    require(calibration["sha256"] == config["weight"] and calibration["workload"] == workload
            and calibration["tuning_seconds"] == config["tuning_seconds"]
            and len(calibration["rows"]) == calibration["timing"]["attempts"] == 6
            and sum(x["correct"] for x in calibration["rows"]) == calibration["timing"]["correct"],
            "invalid calibration")
    phases = data[2:-1]
    orders = config.get("orders", ["fifo"])
    if config.get("confirmation"):
        require(config["confirmation"] in ("reuse","disabled") and config["rounds"] == 10
                and orders == ["fifo","deadline"] and config["queues"] == [8] and config["model"] == "qwen35-4b",
                "unexpected confirmation settings")
    candidates = [(n, order) for n in config["queues"] for order in orders]
    require(len(candidates) == 2 and len(set(candidates)) == 2, "two distinct configurations required")
    count = config["rounds"]
    require(len(phases) == count * 5, "each round needs a trace and four observed phases")
    arms = {arm: {"cold": [], "warm": []} for arm in candidates}
    seen = set()
    for i in range(count):
        manifest = phases[5*i]
        seed = manifest["queue_seed"]
        work = jobs(seed, config["model"])
        for task in work:
            if len(orders) > 1:
                task["send_target"] = True
            msg = task["body"]["messages"][0]
            if config.get("confirmation"):
                task["body"]["cache_prompt"] = config["confirmation"] == "reuse"
                msg["content"] = f"Work order {seed}. " + msg["content"]
            else:
                msg["content"] = f"Queue check {seed}. " + msg["content"]
        require(manifest["jobs"] == work and i == manifest["index"] and seed not in seen,
                "altered application trace")
        seen.add(seed)
        rows = iter(phases[5*i+1:5*i+5])
        for arm in candidates[::(-1 if i % 2 else 1)]:
            for label in ("cold","warm"):
                run = next(rows)
                require(run["workload"] == identity(work) and run["worker"] == calibration["worker_sha256"]
                        and run["index"] == i and run["phase"] == label
                        and (run["queue"], run.get("queue_order", "fifo")) == arm,
                        "source or arrival mismatch")
                verify_phase(run, work, dict(version=2, max_rss=MAX_RSS, max_delay=MAX_DELAY,
                                             max_rss_gap=MAX_SAMPLE_GAP))
                admitted = [r["server_queue_ms"] for r in run["rows"] if r["status"] == "complete"]
                require(run["counter_delta"]["rejected"] == run["rejected"]
                        and all(t is not None and t >= 0 for t in admitted)
                        and all(r["server_queue_ms"] is None or r["server_queue_ms"] <= r["e2e_ms"]+.1
                                for r in run["rows"])
                        and run["admitted_queue_ms"] == distribution(admitted),
                        "queue or rejection counter mismatch")
                if config.get("confirmation") == "disabled":
                    require(all(r.get("cached_tokens") == 0 for r in run["rows"] if r["status"] == "complete"),
                            "cache used in disabled control")
                if len(orders) > 1:
                    require(all(0 < r["target_ms"] <= j["budget_ms"] for r, j in zip(run["rows"],work)),
                            "missing soft target")
                arms[arm][label].append(run)
    summary = {}
    paired = {}
    for arm, times in arms.items():
        key = f"{arm[1]}-{arm[0]}"
        summary[key] = {}
        for label, runs in times.items():
            reference = arms[candidates[0]][label]
            arrivals = [r for p in runs for r in p["rows"]]
            summary[key][label] = {
                **{k: sum(r[k] for r in runs) for k in ("arrivals", "rejected", "failed", "correct",
                                                        "on_time", "credited", "late")},
                "eligible_phases": sum(r["eligible"] for r in runs),
                "observed_outcomes": dict(Counter(r["status"] for r in arrivals)),
                "gateway_disconnects": sum(r["counter_delta"]["cancelled"] for r in runs),
                "observed_hits": sum(r.get("cached_tokens") or 0 for r in arrivals),
                "unknown_hit_counts": sum(r.get("cached_tokens") is None for r in arrivals),
                "worker_startup_s": distribution(p["startup_s"] for p in runs),
                "transport_timeouts": sum(r["status"] == "TimeoutError" for r in arrivals),
                "queue_ms": distribution(r["server_queue_ms"] for r in arrivals),
                "first_ms": distribution(r["first_ms"] for r in arrivals),
                "e2e_ms": distribution(r["e2e_ms"] for r in arrivals),
                "rejected_ms": distribution(r["e2e_ms"] for r in arrivals if r["status"] == "rejected"),
                "stream_gaps_ms": distribution(d for r in arrivals for d in r["stream_gaps_ms"]),
                "peak_rss": max(r["peak_rss"] for r in runs),
                "max_host_p99_ms": max(r["host_ms"]["p99"] for r in runs),
                "requests_s": distribution(r["completed_s"] for r in runs),
                "tokens_s": distribution(r["output_tokens_s"] for r in runs),
                "credited_s": distribution(r["goodput_s"] for r in runs),
            }
            if arm != candidates[0]:
                changes = [r["credited"] - base["credited"] for r, base in zip(runs,reference)]
                pairs = [(r, b) for trial, control in zip(runs,reference)
                         for r,b in zip(trial["rows"],control["rows"])]
                paired[label] = dict(changes=changes, paired_95=paired_interval(changes),
                                     lost_correct=sum(b["correct"] and not r["correct"] for r,b in pairs),
                                     gained_correct=sum(r["correct"] and not b["correct"] for r,b in pairs),
                                     same_inputs=sum(b.get("input_tokens") is not None
                                                     and r.get("input_tokens") == b["input_tokens"] for r,b in pairs),
                                     same_answers=sum(b.get("output_hash") is not None
                                                      and r.get("output_hash") == b["output_hash"] for r,b in pairs),
                                     same_cache=sum(b.get("cached_tokens") is not None
                                                    and r.get("cached_tokens") == b["cached_tokens"]
                                                    for r,b in pairs))
    steady = max(p["peak_rss"] for a in summary.values() for p in a.values())
    initial = startup["startup_and_calibration_rss"]
    require(startup["rss_coverage"]["rss_complete"] and initial > 0, "startup memory coverage incomplete")
    return dict(host=config["hardware"], model=config["model"], estimate=plan["ram_needed"],
                observed_setup=initial, observed_service=steady, initial_seconds=startup["ready_s"],
                calibration=calibration["timing"], settings=summary, comparison=paired, gain_claim=False)


def agent(data):
    head = data[0]
    require(head["network"] == "Linux loopback only" and data[-1]["network_still_isolated"]
            and CATALOG[head["model"]]["sha256"] == head["weights"], "unknown model or isolation")
    results = [x for x in data if x.get("test") == "disconnected-codex"]
    checks = [x for x in data if x.get("protocol")]
    if checks:
        require({(x["protocol"], x["test"]) for x in checks} ==
                {(p,k) for p in ("chat","responses","messages") for k in ("text","schema","tools","cancel")}
                and len(checks) == 12, "incomplete protocol matrix")
        require(all(not x["passed"] or x["observed_cancellations"] >= 1
                    for x in checks if x["test"] == "cancel"), "unobserved disconnect")
    if "rounds" in head:
        require([(r["round"],r["task"]) for r in results] ==
                [(i,t) for i in range(head["rounds"]) for t in head["tasks"]], "missing agent task")
    else:
        require(len(results)==1, "missing Codex probe")
    seen = set()
    for r in results:
        if "error" in r and not r["correct"]:
            continue
        require(r["input_sha256"] not in seen and r["weights_sha256"] == head["weights"]
                and r["codex_sha256"] == CODEX and r["model"] == head["model"], "unmatched Codex exercise")
        seen.add(r["input_sha256"])
        if "expected_sha256" in r:
            require((r["expected_sha256"] == r["actual_sha256"]) == r["answer_correct"], "answer drift")
        if r.get("evidence_version") == 3:
            commands = [a for a in r["command_attempts"] if a["exit"] == 0]
            read = any(a["returned_ticket"] for a in commands)
            read = read and (r["task"] == "ticket" or any(a["returned_red"] for a in commands))
            require(read == r["file_observed"] and len(commands) == r["tool_executions"], "read evidence drift")
        if r["correct"]:
            require(r["exit"] == 0 and r["file_unchanged"] and r["file_observed"] and r["answer_correct"]
                    and r["worker_unchanged"] and r["network"] == head["network"] and r["tool_executions"] > 0
                    and r["responses_started"] >= r["responses_completed"] >= 2
                    and any(a["read_requested"] and not a["exit"] for a in r["command_attempts"]),
                    "unsupported agent credit")
    return dict(host=head["hardware"], model=head["model"], checks=len(checks),
                passed_checks=sum(t["passed"] for t in checks), agent_tasks=len(results),
                correct=sum(r["correct"] for r in results), failures=data[-1]["failures"],
                elapsed_s=distribution(r.get("elapsed_seconds") for r in results))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("paths", nargs="+", type=Path)
    args = p.parse_args()
    out = {}
    for path in args.paths:
        records = list(map(json.loads,path.read_bytes().splitlines()))
        out[path.name] = product(records) if "configuration" in records[0] else agent(records)
    print(json.dumps(out, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
