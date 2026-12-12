"""Reconcile a complete device trial. Never promote timing data automatically."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import statistics

from .measure import distribution, identity, paired_interval
from .nvidia import ENGINE_SHA, VLLM, check_body, comparators, gpu_trace, grade, grid, select
from reflow.models import CATALOG


def require(condition, why):
    if not condition:
        raise ValueError(why)


def validate(pair, expected, index, stage, tasks, cfg):
    require((pair["arm"], pair["index"], pair["stage"]) == (expected, index, stage)
            and pair["workload"] == identity(tasks), "arm or request order changed")
    require([p["phase"] for p in pair["phases"]] == ["cold", "warm"], "missing phase")
    for p in pair["phases"]:
        rows = p["rows"]
        require(len(rows) == len(tasks), "lost arrival")
        for row, task in zip(rows, tasks):
            require(row["id"] == task["id"] and row["budget_ms"] == task["budget_ms"]
                    and row["e2e_ms"] >= 0, "deadline or timing drift")
            ok = False
            if row["status"] == "complete":
                text, calls = row["answer"]
                ids = row["tool_ids"]
                require(len(calls) == len(ids) == len(set(ids)) and all(ids)
                        and identity(row["answer"]) == row["output_hash"], "missing tool or answer evidence")
                ok = grade({"text":text,"calls":[{"name":n,"arguments":a} for n,a in calls]},task)
            require(ok == row["correct"], "incorrect grade")
        valid = bool(p.get("sample_coverage") and p.get("sample_count",0) >= 2
                     and not p.get("monitor_failure") and 0 <= p["max_sample_gap_s"] <= cfg["sampling_gap_s"]
                     and 0 < (p["process_group_rss_peak"] or 0) <= cfg["ram_limit_mib"] << 20
                     and 0 < (p["device_used_peak"] or 0) <= cfg["vram_limit_mib"] << 20
                     and p["wake_ms"]["n"] and p["wake_ms"]["p99"] <= cfg["host_limit_ms"])
        timely = sum(r["correct"] and r["e2e_ms"] <= r["budget_ms"] for r in rows)
        count = sum(r["correct"] for r in rows)
        require(p["correct"] == count and p["on_time"] == timely and p["eligible"] == valid
                and p["credited"] == (timely if valid else 0) and p["failures"] == len(rows)-count,
                "wrong credit or telemetry coverage")


def integrity(record, arm, index):
    follow = check_body(f"Interruption check {index}. " + "Local test. " * 32
                        + "Write only the numbers 1 to 5, separated by commas.")
    require(not record.get("failure") and record["integrity"] == arm.name
            and record["repeat"] == index and record["probe"] == identity(follow)
            and record["seconds"] > 0, "missing comparison against fresh worker")
    prefill, decode = record["checks"]
    reference = record["fresh"]
    require(len(reference["sha256"]) == 64 and reference["completion_tokens"] >= 2
            and reference["prompt_tokens"] > 0, "incomplete fresh output")
    require(prefill["boundary"] == "prefill" and decode["boundary"] == "decode"
            and decode["observed"]["visible_chunks"] >= 2 and decode["after"] == reference,
            "decode interruption mismatch")
    if prefill.get("missing"):
        require(prefill == dict(boundary="prefill",missing=True), "invalid missing observation")
        return False
    require(0 < prefill["observed"]["prefill"] < prefill["observed"]["prompt"]
            and prefill["after"] == reference, "prefill interruption mismatch")
    return True


def summarize(data):
    cfg = data[0]["configuration"]
    require(identity(cfg) == data[0]["id"] and cfg["magnitude_pin"] == ENGINE_SHA and cfg["vllm"] == VLLM
            and cfg["weights"] == CATALOG["qwen35-08b"]["sha256"] and cfg["rounds"] >= 5
            and cfg["tuning_repeats"] >= 2 and cfg["sampling_gap_s"] == 1.0
            and "GeForce" in cfg["gpu"]["name"], "invalid device manifest")
    arms = grid(cfg["concurrency"], cfg["cache_ceiling"])
    require(cfg["grid"] == [asdict(a) | {"name":a.name} for a in arms], "grid mismatch")
    stream = iter(data[1:])
    tuning, used = [], set()
    for i in range(cfg["tuning_repeats"]):
        row = next(stream)
        tasks = gpu_trace(100+i, cfg["concurrency"])
        require(row == {"tune_seed":100+i, "jobs":tasks}, "training input mismatch")
        used.update(identity(j["body"]) for j in tasks)
        for arm in arms[::(-1 if i%2 else 1)]:
            pair = next(stream)
            validate(pair, arm.name, i, "tune", tasks, cfg)
            tuning.append(pair)
    frozen = next(stream)
    selected = {k:select(tuning,g) for k,g in comparators(arms).items()}
    cost = sum(x["elapsed_seconds"] for x in tuning)
    require(frozen["frozen"] == {k:a.name if a else None for k,a in selected.items()}
            and frozen["tuning_seconds"] == cost, "winner or cost mismatch")
    require(selected["stock"] and selected["reflow"] and any(
        a and a.engine=="vllm" for a in selected.values()), "no matched comparator")
    finalists = list(dict.fromkeys([arms[0], *filter(None, selected.values())]))
    require(cfg["integrity_repeats"] == 3, "missing interruption controls")
    controls = []
    for a in finalists:
        for j in range(cfg["integrity_repeats"]):
            check = next(stream)
            controls.append((a.name, integrity(check,a,j), check["seconds"]))
    trials = {a.name:[] for a in finalists}
    for i in range(cfg["rounds"]):
        draw = next(stream)
        tasks = gpu_trace(draw["held_out_seed"], cfg["concurrency"])
        hashes = {identity(x["body"]) for x in tasks}
        require(draw["jobs"] == tasks and len(hashes) == len(tasks) and used.isdisjoint(hashes),
                "held-out request overlap or drift")
        used.update(hashes)
        for arm in finalists[::(-1 if i%2 else 1)]:
            pair = next(stream)
            validate(pair, arm.name, i, "test", tasks, cfg)
            trials[arm.name].append(pair)
    end = next(stream)
    require(end.get("finished") and end.get("artifacts_unchanged") and next(stream, None) is None,
            "unverified ending")
    result = dict(hardware=cfg["gpu"], winners=frozen["frozen"], tuning_s=cost,
                  integrity_s=sum(x[2] for x in controls), controls_with_decode=len(controls),
                  missing_prefill=[k for k,ok,_ in controls if not ok],
                  failed_tuning_trials=sum(bool(x["error"]) for x in tuning),
                  unverified=end["review_needed"], gain_claim=False, tuning_payback=None, performance={})
    for name, runs in trials.items():
        report = dict(capture_log=[t.get("capture_log") for t in runs],
                      device_used_after_exit=distribution(t["device_used_after"] for t in runs))
        for index, state in enumerate(("cold","warm")):
            phases = [t["phases"][index] for t in runs]
            rows = [r for p in phases for r in p["rows"]]
            values = dict(arrivals=len(rows), rejected=sum(r["status"] == "rejected" for r in rows),
                          failed=sum(not r["correct"] for r in rows),
                          late=sum(r["e2e_ms"] > r["budget_ms"] for r in rows),
                          eligible=sum(p["eligible"] for p in phases), credited=sum(p["credited"] for p in phases),
                          stream_ms=distribution(x for r in rows for x in r.get("stream_gaps_ms",[])))
            for field in ("first_ms","e2e_ms","server_queue_ms","dispatch_wait_ms","native_queue_ms"):
                values[field] = distribution(r.get(field) for r in rows)
            for field in ("device_used_peak","process_group_rss_peak","output_tokens_s","completed_s","load_seconds"):
                values[field] = distribution(p.get(field) for p in phases)
            values["host_p99_ms"] = distribution(p.get("wake_ms",{}).get("p99") for p in phases)
            values["credited_s"] = distribution(p["credited"]/p["elapsed_seconds"] for p in phases
                                                if p.get("elapsed_seconds"))
            report[state] = values
        result["performance"][name] = report
    result["comparisons"] = {}
    for baseline, candidate in (("stock","reflow"),("vllm-eager","reflow"),("vllm-compiled","reflow"),
                                ("vllm-graphs","reflow"),("vllm-simple","vllm-joint"),
                                ("vllm-compiled","vllm-joint")):
        if not (selected[baseline] and selected[candidate]):
            continue
        stats = {}
        for k, state in enumerate(("cold","warm")):
            pairs = [(a["phases"][k],b["phases"][k]) for a,b in
                     zip(trials[selected[baseline].name], trials[selected[candidate].name])]
            delta = [b["credited"]-a["credited"] for a,b in pairs]
            aligned = [(a,b) for x,y in pairs for a,b in zip(x["rows"],y["rows"])]
            same = lambda field: sum(a.get(field) is not None and a.get(field)==b.get(field) for a,b in aligned)
            stats[state] = dict(delta=delta, mean=statistics.mean(delta), paired_95=paired_interval(delta),
                                count=len(aligned), same_output=same("output_hash"),
                                same_input_tokens=same("input_tokens"), same_cache=same("cached_tokens"),
                                lost=sum(a["correct"] and not b["correct"] for a,b in aligned))
        result["comparisons"][baseline+" to "+candidate] = stats
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(list(map(json.loads, args.ledger.read_bytes().splitlines()))), indent=2))
