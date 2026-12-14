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
from .nvidia import (ENGINE_SHA, VLLM, check_body, finalists, gpu_trace, grade, grid,
                     holdout_order, remaining_rounds, wake_delays, wake_covered)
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
    ticks=p.get("wake_ticks_s")
    require(all(nonnegative(t) for t in readings) and distribution(readings)==p["wake_ms"]
            and readings==wake_delays(ticks), "invalid host wake")
    require(ticks[-1]>=times[-1] and ticks[-1]>=p["elapsed_seconds"],"closing timeline mismatch")
    return bool(covered and wake_covered(ticks,p["elapsed_seconds"]) and 0<(p["process_group_rss_peak"] or 0)<=cfg["ram_limit_mib"]<<20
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
    setup=pair["initial_observation_s"]
    require(setup is None if "before" in errors else nonnegative(setup),"missing initial observation cost")
    require(pair["error"] not in ("TemplateChanged","IncompleteShutdown") or pair["abort"],
            "continued after fatal integrity error")
    total = setup or 0.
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
            require(bool(p.get("wake_ticks_s")) and nonnegative(p["wake_ticks_s"][-1]),"missing wake coverage")
            total+=p["wake_ticks_s"][-1]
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
        valid = (not unavailable and coverage(p,cfg) and not errors and not pair["abort"] and not pair["error"])
        timely = sum(r["correct"] and r["e2e_ms"] <= r["budget_ms"] for r in rows)
        count = sum(r["correct"] for r in rows)
        expected_counts = dict(correct=count,on_time=timely,credited=timely if valid else 0,
                               failures=len(rows)-count,rejected=sum(r["status"]=="rejected" for r in rows))
        require(p["eligible"] is valid and all(type(p[k]) is int and p[k]==v for k,v in expected_counts.items()),
                "wrong credit, rejection count or telemetry coverage")
    require(total<=pair["elapsed_seconds"]+.000001, "pair duration excludes service")


def integrity(record, arm, index, context=4096):
    follow = check_body(f"Interruption check {index}. " + "Local test. " * 32
                        + "Write only the numbers 1 to 5, separated by commas.")
    require(not record.get("failure") and record["integrity"] == arm.name
            and record["repeat"] == index and record["probe"] == identity(follow)
            and nonnegative(record["seconds"]) and record["seconds"] > 0, "missing comparison against fresh worker")
    require(record["launches"]==["reference","prefill","decode"], "missing separate workers")
    prefill, decode = record["checks"]
    reference = record["fresh"]
    require(re.fullmatch("[a-f0-9]{64}",reference["sha256"])
            and type(reference["completion_tokens"]) is type(reference["prompt_tokens"]) is int
            and 2<=reference["completion_tokens"]<=follow["max_tokens"]
            and 0<reference["prompt_tokens"]<=context-reference["completion_tokens"],"incomplete fresh output")
    require(prefill["boundary"] == "prefill" and decode["boundary"] == "decode"
            and type(decode["observed"]["visible_chunks"]) is int
            and 2<=decode["observed"]["visible_chunks"]<=follow["max_tokens"]
            and identity(decode["after"])==identity(reference),
            "decode interruption mismatch")
    if prefill.get("missing"):
        require(prefill == dict(boundary="prefill",missing=True), "invalid missing observation")
        return False
    require(all(type(prefill["observed"][k]) is int for k in ("prefill","prompt"))
            and 0 < prefill["observed"]["prefill"] < prefill["observed"]["prompt"]<=context
            and identity(prefill["after"])==identity(reference), "prefill interruption mismatch")
    return True


def contrast(before,after,tuning_s,controls_verified):
    """Account for the full grid cost. Never equate an accounting check with deployment."""
    pairs=list(zip(before,after,strict=True))
    changes={}
    eligible=controls_verified and all(not a["error"] and not b["error"] for a,b in pairs)
    for k,state in enumerate(("cold","warm")):
        phases=[(a["phases"][k],b["phases"][k]) for a,b in pairs]
        delta=[b["credited"]-a["credited"] for a,b in phases]
        aligned=[(a,b) for x,y in phases for a,b in zip(x["rows"],y["rows"],strict=True)]
        def same(field):
            return sum(a.get(field) is not None and a[field]==b.get(field) for a,b in aligned)
        def timely(row):
            return row["correct"] and row["e2e_ms"]<=row["budget_ms"]
        lost=sum(a["correct"] and not b["correct"] for a,b in aligned)
        late=sum(x["eligible"] and timely(a) and not (y["eligible"] and timely(b)) for x,y in phases
                 for a,b in zip(x["rows"],y["rows"],strict=True))
        losses=sum(a["status"]=="complete" and b["status"]!="complete" for a,b in aligned)
        matched=sum(all(a.get(field) is not None and a[field]==b.get(field)
                        for field in ("output_hash","input_tokens","output_tokens","cached_tokens"))
                    and a["status"]==b["status"]=="complete" for a,b in aligned)
        eligible &= (all(a["eligible"] and b["eligible"] for a,b in phases)
                     and matched==len(aligned) and not lost and not late and min(delta)>0)
        changes[state]=dict(delta=delta,mean=statistics.mean(delta),paired_95=paired_interval(delta),
                            count=len(aligned),same_output=same("output_hash"),
                            same_input_tokens=same("input_tokens"),same_cache=same("cached_tokens"),
                            same_output_tokens=same("output_tokens"),matched=matched,lost=lost,
                            lost_credit=late,lost_completions=losses,
                            gained_credit=sum(y["eligible"] and timely(b) and not (x["eligible"] and timely(a))
                                for x,y in phases for a,b in zip(x["rows"],y["rows"],strict=True)))
    saved=[a["elapsed_seconds"]-b["elapsed_seconds"] for a,b in pairs]
    eligible &= min(saved)>0
    changes["whole_replay"]=dict(wall_s_saved=saved,mean_s=statistics.mean(saved),paired_95=paired_interval(saved),
                                 tuning_s=tuning_s,controls_observed=controls_verified,
                                 conditional_replays=(math.ceil(tuning_s/statistics.mean(saved)) if eligible else None),
                                 gain_claim=False)
    return changes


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
    require(cfg["rounds"]<=remaining_rounds(cfg["concurrency"],cfg["tuning_repeats"]),
            "impossible number of disjoint rounds")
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
            require(not pair["abort"],"tuning continued after fatal error")
            tuning.append(pair)
    frozen = next(stream)
    selected = finalists(arms,tuning)
    cost = sum(x["elapsed_seconds"] for x in tuning)
    require(frozen["frozen"] == {k:a.name if a else None for k,a in selected.items()}
            and frozen["tuning_seconds"] == cost, "winner or cost mismatch")
    require(selected["stock"] and selected["reflow"] and any(
        a and a.engine=="vllm" for a in selected.values()), "no matched comparator")
    tested = holdout_order(selected)
    require(cfg["integrity_repeats"] == 3, "missing interruption controls")
    controls = []
    references={}
    for a in tested:
        for j in range(cfg["integrity_repeats"]):
            check = next(stream)
            controls.append((a.name, integrity(check,a,j,cfg["context"]), check["seconds"]))
            references[a.name,j]=identity(check["fresh"])
    trials = {a.name:[] for a in tested}
    for i in range(cfg["rounds"]):
        draw = next(stream)
        tasks = gpu_trace(draw["held_out_seed"], cfg["concurrency"],exclude=used)
        hashes = {identity(x["body"]) for x in tasks}
        require(draw["jobs"] == tasks and len(hashes) == len(tasks) and used.isdisjoint(hashes),
                "held-out request overlap or drift")
        used.update(hashes)
        for arm in tested[::(-1 if i%2 else 1)]:
            pair = next(stream)
            validate(pair, arm.name, i, "test", tasks, cfg)
            require(not pair["abort"],"testing continued after fatal error")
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
    contrasts=[("stock","reflow"),("stock-default","reflow-default"),("stock","reflow-at-stock"),
               ("vllm-best","reflow"),("vllm-eager","reflow"),("vllm-compiled","reflow"),
               ("vllm-graphs","reflow"),("vllm-simple","vllm-joint"),("vllm-compiled","vllm-joint")]
    contrasts.extend((k,"vllm-joint") for k in selected if k.startswith("joint-"))
    missing=set(result["missing_prefill"])
    result["unavailable_controls"]=[name for name,v in selected.items() if not v]
    for baseline,candidate in contrasts:
        if not (selected[baseline] and selected[candidate]):
            continue
        a,b=selected[baseline].name,selected[candidate].name
        observed=not missing.intersection({a,b}) and all(
            references[a,j]==references[b,j] for j in range(cfg["integrity_repeats"]))
        result["comparisons"][baseline+" to "+candidate]=contrast(trials[a],trials[b],cost,observed)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(list(map(strict_json, args.ledger.read_bytes().splitlines()))), indent=2))
