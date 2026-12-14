"""Pair the original read-only diagnosis with one separate local formatting turn."""
from __future__ import annotations

import argparse
from functools import partial
import json
import math
from pathlib import Path
import re

from reflow.client import strict_json
from . import code_tasks as code, final_turn as split
from .codex_pairs import BUDGET, completion, limits, sha
from .measure import distribution, identity, paired_interval
from .protocols import require

MODES=("direct","split")
PLAN=dict(split.PLAN,rounds=code.ROUNDS,study="paired-extraction",arms=list(MODES))


def experiment(home,binary,path):
    def handler(mode,frozen):
        return code.exercise if mode=="direct" else partial(split.with_final,frozen=frozen)
    code.run_pairs(home,binary,path,MODES,PLAN,lambda:split.Split(code.QUESTION),handler)


def read(path):
    return list(map(strict_json,path.read_bytes().splitlines()))


def previous():
    root=Path(__file__).resolve().parents[1]/"evidence"/"serving"
    seen={identity(code.generate(0,split.single.PILOT)[0])}
    for job in ("code-startup","code","format"):
        for index in (1,2):
            seen.update(r["input_sha256"] for r in read(root/f"{job}-{index}.jsonl") if "code_draw" in r)
    return seen


def digest(value):
    return isinstance(value,str) and bool(re.fullmatch("[a-f0-9]{64}",value))


def source_of(row):
    answer=row["result"]
    return answer.get("source",answer)


def source_calls(row):
    return row["calls"][:-1] if "final_request" in row["result"] and row["calls"] and (
        row["calls"][-1]["request"]==row["result"]["final_request"]) else row["calls"]


def check_attempt(mode,row,trial,answer,inputs,worker):
    outcome,calls,t=row["result"],row["calls"],row["elapsed"]
    src=source_of(row)
    require(row["budget"]==BUDGET[row["phase"]] and (t is not None and math.isfinite(t) and t>0 or
            t is None and trial["failure"] and not calls and not row.get("reading")),"changed deadline or clock")
    for q in calls:
        require(all(digest(q[k]) for k in ("request","wire_sha256","tools_hash","inputs_hash")) and
                q["request"]==q["before_instruction"] and 0<q["elapsed_ms"]<=t*1000+.5 and
                ("queue_ms" not in q or 0<=q["queue_ms"]<=q["elapsed_ms"]) and
                ("hits" not in q or 0<=q["hits"]<=q["inputs"]),"invalid request measurement")
    require(mode=="split" or "source" not in outcome,"mixed strategy")
    if "error" in src:
        require(set(src)=={"correct","error"} and src["correct"] is False,"ambiguous CLI failure")
    else:
        require(src["input_sha256"]==inputs and src["expected_sha256"]==sha(answer)
                and src["worker_sha256"]==worker and digest(src["actual_sha256"])
                and all(all(type(c[k]) is bool for k in ("ok","read","reproduced")) for c in src["commands"])
                and src["correct"] is code.correct(src),"changed answer, source or worker")
    if mode=="split":
        require("source" in outcome or "error" in outcome,"missing CLI evidence")
        separate="final_request" in outcome
        if separate:
            require(split.complete_source(src) and outcome["diagnosis_sha256"]==src["actual_sha256"]
                    and digest(outcome["final_request"]),"unverified diagnosis before formatting")
        if separate and "error" not in outcome:
            target=split.single.expected(answer)
            require(outcome["formatted"] is True and len(source_calls(row))==len(calls)-1
                    and calls[-1]["tools_hash"]==identity(None)
                    and calls[-1]["request"]==calls[-1]["client_hash"]
                    and set(outcome["field_sha256"])==set(target)
                    and all(digest(v) for v in outcome["field_sha256"].values())
                    and digest(outcome["literal_sha256"])
                    and completion(dict(src,correct=True),calls[:-1]),"incomplete or modified formatting request")
            fields=outcome["field_sha256"]=={k:sha(v) for k,v in target.items()}
            require(outcome["correct"] is fields and (outcome["literal_sha256"]==sha(answer))==fields,
                    "wrong literal or fields")
        else:
            require(outcome["correct"] is False and "field_sha256" not in outcome,"failed extraction credited")
    ok=completion(outcome,calls)
    valid=bool(row.get("reading") and limits(row["reading"]))
    require(row["eligible"] is valid and row["correct"] is ok and
            row["credit"]==int(ok and valid and t<=row["budget"]),"invalid credit")
    return ok


def covered(row):
    r=row.get("reading")
    if not r or not row["eligible"]:
        return False
    h=r["host"]
    values=[h[k] for k in ("min","p50","p95","p99","max")]
    return (type(r["rss_samples"]) is int and type(h["n"]) is int and h["n"]>=2
            and all(math.isfinite(x) and x>=0 for x in values) and sorted(values)==values
            and r["rss_samples"]*r["max_rss_gap_s"]>=row["elapsed"]
            and (h["n"]+1)*(.05+h["max"]/1000)>=row["elapsed"])


def describe(rows):
    stats=code.summarize([dict(r,result=source_of(r)) for r in rows])
    for key in ("returned_ticket","returned_function","operator_suffix","exact_replies","harness_errors"):
        stats["cli_"+key]=stats.pop(key)
    calls=[q for r in rows for q in r["calls"]]
    def complete(r):
        result=r["result"]
        return ("error" not in result and "error" not in source_of(r) and
                type(source_of(r).get("exit")) is int and source_of(r)["exit"]==0 and
                completion(dict(source_of(r),correct=True),source_calls(r)) and
                completion(dict(result,correct=True),r["calls"]) and
                all(q.get("first_ms") is not None for q in r["calls"]))
    wall=sum(r["elapsed"] or 0 for r in rows)
    stats.update(completed=sum(complete(r) for r in rows),coverage=sum(covered(r) for r in rows),
                 rejected_calls=sum(400<=q.get("status",0)<600 for q in calls),
                 errors=sum("error" in r["result"] or "error" in source_of(r) for r in rows),
                 timeouts=sum(source_of(r).get("exit")=="timeout" for r in rows),
                 formatting_calls=sum(len(r["calls"])-len(source_calls(r)) for r in rows),
                 formatted=sum("field_sha256" in r["result"] for r in rows),
                 format_ms=distribution(r["calls"][-1]["elapsed_ms"] for r in rows
                                        if len(r["calls"])>len(source_calls(r))),
                 response_ms=distribution(q["elapsed_ms"] for q in calls),
                 observed_task_s=wall,credits_per_s=stats["credits"]/wall if wall and
                 all(r["elapsed"] for r in rows) else None)
    return stats


def compare_phase(groups):
    a,b=(groups[m] for m in MODES)
    pairs=list(zip(a,b,strict=True))
    delta=[r["credit"]-l["credit"] for l,r in pairs]
    stats={m:describe(groups[m]) for m in MODES}
    def equal(field,initial=False):
        def values(r):
            return [q.get(field) for q in (r["calls"][:1] if initial else source_calls(r))]
        all_values=[(values(l),values(r)) for l,r in pairs]
        valid=[(x,y) for x,y in all_values if x and y and None not in x+y]
        return dict(pairs=len(valid),same=sum(x==y for x,y in valid))
    first=equal("wire_sha256",True)
    complete=first["same"]==code.ROUNDS and all(s["completed"]==s["coverage"]==code.ROUNDS and
                 not s["failed_calls"] and not s["errors"] for s in stats.values())
    lost=sum(l["correct"] and not r["correct"] for l,r in pairs)
    interval=paired_interval(delta)
    return dict(arms=stats,delta=delta,paired_95=interval,complete=complete,lost_correct=lost,
                lost_credit=delta.count(-1),gained=delta.count(1),first=first,
                cli_wire=equal("wire_sha256"),cli_cache_hits=equal("hits"),
                same_diagnosis=sum(source_of(l).get("actual_sha256") is not None and
                    source_of(l)["actual_sha256"]==source_of(r).get("actual_sha256") for l,r in pairs),
                passed=bool(complete and interval[0]>0 and not lost and min(delta)>=0))


def review(records):
    require(len(records)==3+3*code.ROUNDS and records[-1]=={"verified_end":True},"incomplete trial")
    cfg=records[0]["configuration"]
    require(records[0]["id"]==identity(cfg) and all(cfg[k]==v for k,v in PLAN.items()) and
            re.fullmatch("[0-9a-f]{40}",cfg["revision"]) and cfg["cpu_count"]>=1 and
            cfg["hardware"]!="unknown" and set(cfg["binaries"])==set(MODES)
            and len(set(cfg["binaries"].values()))==1 and digest(cfg["binaries"]["direct"]),"changed configuration")
    cache=records[1]["calibrated"]
    require(cache["count"]>0 and cache["bytes"]>0 and digest(cache["sha256"]) and
            records[1]["seconds"]>0,"invalid starting cache")
    history={p:{m:[] for m in MODES} for p in BUDGET}
    seen=previous()
    stable=0
    for i in range(code.ROUNDS):
        draw=records[2+3*i]
        files,*_,answer=code.generate(i,draw["seed"])
        inputs=identity(files)
        require(draw["code_draw"]==i and draw["input_sha256"]==inputs and inputs not in seen,
                "incorrect, previous or repeated fixture")
        seen.add(inputs)
        first=set()
        for j,mode in enumerate(code.order(i,MODES)):
            trial=records[3+3*i+j]
            require(trial["run"]==mode and trial["index"]==i and trial["initial_cache"]==cache and
                    [r["phase"] for r in trial["rows"]]==list(BUDGET),"unmatched arm order, inputs or phases")
            split.check_trial(trial)
            stable+=trial["final_cache"]==cache
            for r in trial["rows"]:
                check_attempt(mode,r,trial,answer,inputs,cfg["binaries"][mode])
                if r["calls"]:
                    first.add(r["calls"][0]["wire_sha256"])
                history[r["phase"]][mode].append(r)
        require(len(first)<=1,"changed initial request")
    phases={p:compare_phase(history[p]) for p in BUDGET}
    return dict(hardware=cfg["hardware"],revision=cfg["revision"],phases=phases,stable_kernel_copies=stable,
                calibration_s=records[1]["seconds"],startup_s=distribution(r.get("startup_s") for r in records
                if "run" in r),passed=all(v["passed"] for v in phases.values()),serving_gain=False,
                tuning_payback=None,vram=None)


def compare(sets):
    require(len(sets)==2,"two jobs required")
    reports=[review(data) for data in sets]
    fixtures={r["input_sha256"] for data in sets for r in data if "code_draw" in r}
    require(len(fixtures)==2*code.ROUNDS and len({r["revision"] for r in reports})==1,
            "duplicate module or unmatched revisions")
    return dict(unique=len(fixtures),task_recommendation=all(r["passed"] for r in reports),serving_gain=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--home",type=Path)
    p.add_argument("--codex",type=Path)
    a=p.parse_args()
    if a.home or a.codex:
        require(a.home and a.codex and len(a.ledger)==1,"need paths for one offline experiment")
        experiment(a.home.resolve(),a.codex.resolve(),a.ledger[0])
    data=[read(path) for path in a.ledger]
    report=review(data[0]) if len(data)==1 else compare(data)
    print(json.dumps(report,sort_keys=True,indent=2))
    if a.home and not all(v["complete"] for v in report["phases"].values()):
        raise SystemExit("incomplete measurements or failed requests")
