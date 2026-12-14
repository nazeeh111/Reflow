"""Reconcile a complete device trial. Never promote timing data automatically."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import math
import re
from pathlib import Path
import statistics

from .measure import distribution, identity, paired_interval
from .nvidia import ENGINE_SHA, VLLM, check_body, comparators, gpu_trace, grade, grid, select
from reflow.models import CATALOG
from reflow.client import strict_json
from .gpu_inputs import MATCHED_TEMPLATE, TOKENIZER_SHA, expected_pins


def require(condition, why):
    if not condition:
        raise ValueError(why)


def nonnegative(n):
    return type(n) in (int,float) and math.isfinite(n) and n>=0


def coverage(p, cfg):
    """Recompute observed gaps and peaks, including the start and end of the phase."""
    samples = p["samples"]
    require(type(p["sample_count"]) is int and p["sample_count"]==len(samples)
            and all(nonnegative(t) and type(r) is int and r>0 and type(v) is int and v>=0
                    for t,r,v in samples), "invalid device samples")
    times = [0]+[s[0] for s in samples]
    gaps = [b-a for a,b in zip(times,times[1:])]
    peak = max(gaps, default=None)
    require(all(g>=0 for g in gaps) and
            (p["max_sample_gap_s"] is None if peak is None else
             nonnegative(p["max_sample_gap_s"]) and math.isclose(peak,p["max_sample_gap_s"],abs_tol=1e-7)),
            "sample timing mismatch")
    covered = bool(len(samples)>=2 and not p.get("monitor_failure")
                   and times[-1]>=p["elapsed_seconds"] and peak<=cfg["sampling_gap_s"])
    require(p["sample_coverage"] is covered, "invalid coverage")
    for i,field in enumerate(("process_group_rss_peak","device_used_peak"),1):
        observed = max((s[i] for s in samples),default=0) or None
        require(p[field]==observed, "memory peak mismatch")
    readings = p["wake_samples_ms"]
    require(all(nonnegative(t) for t in readings) and distribution(readings)==p["wake_ms"], "invalid host wake")
    return bool(covered and 0<(p["process_group_rss_peak"] or 0)<=cfg["ram_limit_mib"]<<20
                and 0<(p["device_used_peak"] or 0)<=cfg["vram_limit_mib"]<<20
                and readings and p["wake_ms"]["p99"]<=cfg["host_limit_ms"])


def validate(pair, expected, index, stage, tasks, cfg):
    require((pair["arm"], pair["index"], pair["stage"]) == (expected, index, stage)
            and pair["workload"] == identity(tasks), "arm or request order changed")
    require([p["phase"] for p in pair["phases"]] == ["cold", "warm"], "missing phase")
    require(nonnegative(pair["elapsed_seconds"]) and pair["elapsed_seconds"]>0, "invalid pair duration")
    errors = pair["observation_errors"]
    require(type(pair["abort"]) is bool and set(errors)<=set(("before","after","capture"))
            and (not (errors or pair["abort"]) or pair["error"]),"missing observation failure")
    for boundary in ("before","after"):
        used = pair["device_used_"+boundary]
        require(used is None if boundary in errors else type(used) is int and used>=0,
                "unverified device reading")
    total = 0
    for p in pair["phases"]:
        rows = p["rows"]
        require(len(rows) == len(tasks), "lost arrival")
        unavailable = any(r["status"]=="unavailable" for r in rows)
        if unavailable:
            require(pair["error"] and all(r["status"]=="unavailable" for r in rows)
                    and not p.get("sample_coverage"), "unexplained unavailable phase")
        else:
            require(nonnegative(p["load_seconds"]) and nonnegative(p["elapsed_seconds"])
                    and p["load_seconds"]<p["elapsed_seconds"], "invalid phase clock")
            total += p["elapsed_seconds"]
        intervals = []
        for row, task in zip(rows, tasks, strict=True):
            require(row["id"] == task["id"] and row["budget_ms"] == task["budget_ms"]
                    and type(row["correct"]) is bool, "deadline or grade drift")
            if unavailable:
                require(row["e2e_ms"] is None and not row["correct"], "invented offer timing")
                continue
            duration, dispatch = row["e2e_ms"], row["dispatch_wait_ms"]
            require(nonnegative(duration) and nonnegative(dispatch) and dispatch<=duration
                    and 1000*p["load_seconds"]<=dispatch+task["at_ms"]+.001
                    and duration+task["at_ms"]<=1000*p["elapsed_seconds"]+.001,
                    "arrival clock excludes startup or dispatch")
            if dispatch<duration:
                intervals.extend([(task["at_ms"]+dispatch,1),(task["at_ms"]+duration,-1)])
            code = row.get("http")
            require((code is None or type(code) is int and 100<=code<600)
                    and (row["status"]=="rejected")== (code in (400,413,422,429,503))
                    and (row["status"]!="complete" or code==200),"HTTP status mismatch")
            for field in ("first_ms","server_queue_ms","queued_to_progress_ms"):
                n = row.get(field)
                require(n is None or nonnegative(n) and n<=duration+.001, "invalid response interval")
            if row.get("first_ms") is not None:
                require(row["first_ms"]>=dispatch, "first event before dispatch")
            gaps = row.get("stream_gaps_ms",[])
            require(not gaps or row.get("first_ms") is not None and all(nonnegative(t) for t in gaps)
                    and row["first_ms"]+sum(gaps)<=duration+.001,"bad stream gap")
            if row.get("server_queue_ms") is not None:
                require(dispatch+row["server_queue_ms"]<=duration+.01,"queue longer than request")
            ok = False
            tokens = row.get("output_tokens")
            if tokens is not None:
                require(type(tokens) is int and 0<=tokens<=task["body"]["max_tokens"]
                        and type(row.get("input_tokens")) is int and row["input_tokens"]>0,
                        "invalid usage")
            hits = row.get("cached_tokens")
            require(hits is None or type(hits) is int and 0<=hits<=row.get("input_tokens",-1),
                    "invalid cache observation")
            if row["status"] == "complete":
                text, calls = row["answer"]
                ids = row["tool_ids"]
                require(len(calls) == len(ids) == len(set(ids))
                        and all(isinstance(cid,str) and cid.strip() for cid in ids)
                        and identity(row["answer"]) == row["output_hash"], "missing tool or answer evidence")
                ok = grade({"text":text,"calls":[{"name":n,"arguments":a} for n,a in calls]},task)
            require(ok is row["correct"], "incorrect grade")
        active = 0
        for _,change in sorted(intervals):
            active += change
            require(0<=active<=cfg["concurrency"], "in-flight limit exceeded")
        if not unavailable:
            outputs = [r.get("output_tokens") for r in rows]
            tokens_s = None if None in outputs else sum(outputs)/p["elapsed_seconds"]
            completed_s = sum(r["status"]=="complete" for r in rows)/p["elapsed_seconds"]
            require(p["output_tokens_s"]==tokens_s and p["completed_s"]==completed_s,
                    "unreconciled throughput")
        valid = (not unavailable and coverage(p,cfg) and not errors and not pair["abort"])
        timely = sum(r["correct"] and r["e2e_ms"] <= r["budget_ms"] for r in rows)
        count = sum(r["correct"] for r in rows)
        expected_counts = dict(correct=count,on_time=timely,credited=timely if valid else 0,
                               failures=len(rows)-count,rejected=sum(r["status"]=="rejected" for r in rows))
        require(p["eligible"] is valid and all(type(p[k]) is int and p[k]==v for k,v in expected_counts.items()),
                "wrong credit, rejection count or telemetry coverage")
    require(total<=pair["elapsed_seconds"]+.000001, "pair duration excludes service")


def integrity(record, arm, index):
    follow = check_body(f"Interruption check {index}. " + "Local test. " * 32
                        + "Write only the numbers 1 to 5, separated by commas.")
    require(not record.get("failure") and record["integrity"] == arm.name
            and record["repeat"] == index and record["probe"] == identity(follow)
            and nonnegative(record["seconds"]) and record["seconds"] > 0, "missing comparison against fresh worker")
    require(record["launches"]==["reference","prefill","decode"], "missing separate workers")
    prefill, decode = record["checks"]
    reference = record["fresh"]
    require(re.fullmatch("[a-f0-9]{64}",reference["sha256"]) and reference["completion_tokens"] >= 2
            and reference["prompt_tokens"] > 0, "incomplete fresh output")
    require(prefill["boundary"] == "prefill" and decode["boundary"] == "decode"
            and decode["observed"]["visible_chunks"] >= 2 and decode["after"] == reference,
            "decode interruption mismatch")
    if prefill.get("missing"):
        require(prefill == dict(boundary="prefill",missing=True), "invalid missing observation")
        return False
    require(all(type(prefill["observed"][k]) is int for k in ("prefill","prompt"))
            and 0 < prefill["observed"]["prefill"] < prefill["observed"]["prompt"]
            and prefill["after"] == reference, "prefill interruption mismatch")
    return True


def summarize(data):
    cfg = data[0]["configuration"]
    require(identity(cfg) == data[0]["id"] and cfg["magnitude_pin"] == ENGINE_SHA and cfg["vllm"] == VLLM
            and cfg["weights"] == CATALOG["qwen35-08b"]["sha256"] and cfg["rounds"] >= 5
            and cfg["tuning_repeats"] >= 2 and cfg["sampling_gap_s"] == 1.0
            and "GeForce" in cfg["gpu"]["name"], "invalid device manifest")
    require(cfg["loader"]==expected_pins() and cfg["tokenizer"]==TOKENIZER_SHA
            and cfg.get("vllm_template")==MATCHED_TEMPLATE
            and cfg["stock"]!=cfg["reflow"] and all(re.fullmatch("[a-f0-9]{64}",cfg[k])
                                                     for k in ("stock","reflow","harness"))
            and type(cfg["context"]) is int and cfg["context"]>=1024
            and all(type(cfg[f]) is int and cfg[f]>0 for f in ("ram_limit_mib","vram_limit_mib"))
            and (cfg["vram_limit_mib"]<<20)<=cfg["gpu"]["capacity"]
            and nonnegative(cfg["host_limit_ms"]) and cfg["host_limit_ms"]>0,
            "unmatched comparator, loader or budget")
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
    require(end.get("finished") is True and end.get("artifacts_unchanged") is True
            and end.get("promotion") is False and not list(stream),
            "unverified ending")
    result = dict(hardware=cfg["gpu"], winners=frozen["frozen"], tuning_s=cost,
                  integrity_s=sum(x[2] for x in controls), controls_with_decode=len(controls),
                  missing_prefill=[k for k,ok,_ in controls if not ok],
                  failed_tuning_trials=sum(bool(x["error"]) for x in tuning),
                  unverified=end["review_needed"], gain_claim=False, tuning_payback=None, performance={})
    for name, runs in trials.items():
        report = dict(capture_log=[t.get("capture_log") for t in runs],
                      observation_errors=[t["observation_errors"] for t in runs],
                      device_used_after_exit=distribution(t["device_used_after"] for t in runs))
        for index, state in enumerate(("cold","warm")):
            phases = [t["phases"][index] for t in runs]
            rows = [r for p in phases for r in p["rows"]]
            values = dict(arrivals=len(rows), rejected=sum(r["status"] == "rejected" for r in rows),
                          failed=sum(not r["correct"] for r in rows),
                          unavailable=sum(r["status"]=="unavailable" for r in rows),
                          late=sum(r["e2e_ms"] is not None and r["e2e_ms"]>r["budget_ms"] for r in rows),
                          eligible=sum(p["eligible"] for p in phases), credited=sum(p["credited"] for p in phases),
                          stream_ms=distribution(x for r in rows for x in r.get("stream_gaps_ms",[])))
            for field in ("first_ms","e2e_ms","server_queue_ms","dispatch_wait_ms","queued_to_progress_ms"):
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
    print(json.dumps(summarize(list(map(strict_json, args.ledger.read_bytes().splitlines()))), indent=2))
