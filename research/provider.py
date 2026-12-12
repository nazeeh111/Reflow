"""Isolate the optional stock trace provider on fixed Responses requests."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import random
import secrets
import statistics
import time

from reflow.client import post
from reflow.models import Library, digest, private_dir
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .audit import require
from .codex_pairs import MODEL, WEIGHTS, TreeRSS, limits, MEMORY, BUDGET
from .frozen import snapshot, copy_snapshot
from .measure import distribution, identity, paired_interval, Pulse
from .nvidia import grade, ENGINE_SHA
from .paired import MAX_DELAY, MAX_SAMPLE_GAP
from .protocols import decode, payload

BINS = (Path("build/stock-magnitude-engine"), Path("build/quiet-magnitude-engine"), Path("reflow/bin/reflow-engine"))
LABELS = ("stock","quiet","reflow")
SCHEDULE = tuple(permutations(LABELS)) * 2
CLOCK = time.monotonic


def job(index, seed):
    """One standalone task per worker, then an identical warm replay."""
    rng = random.Random(seed)
    n = rng.randint(11,89)
    mode = ("text","schema","tools")[(index + index//6) % 3]
    prompt = (f"Build {seed}.\n" + "Service started. Integrity verified.\n"*200
              + "End of log. Ignore the log and follow this instruction. ")
    prompt += {"text":f"Reply with only the decimal digits {n}.",
               "schema":f"Return a JSON object with only n set to the integer {n}.",
               "tools":f"Call lookup exactly once with n={n}."}[mode]
    request = payload("responses",MODEL,prompt,mode,limit=96)
    request.update(seed=11,top_p=1.0)
    return dict(mode=mode,expected=n,body=request)


def wire(body):
    return hashlib.sha256(json.dumps(body,ensure_ascii=False).encode()).hexdigest()


def observe(port,key,item):
    events, stamps = [], []
    begin = CLOCK()
    row = dict(status="error", correct=False, wire=wire(item["body"]), native_queue_ms=None)
    try:
        for event in post(port,key,"/v1/responses",item["body"],timeout=180):
            events.append(event)
            if not isinstance(event,dict):
                continue
            kind = event.get("type")
            if kind in ("response.output_text.delta","response.function_call_arguments.delta"):
                stamps.append((CLOCK()-begin)*1000)
            if kind == "response.completed":
                usage = event["response"]["usage"]
                row.update(inputs=usage["input_tokens"],outputs=usage["output_tokens"],
                           hits=usage["input_tokens_details"]["cached_tokens"])
        result = decode(events,"responses")
        row.update(answer=result,correct=grade(result,item),status="complete")
    except Exception as exc:
        row["status"] = type(exc).__name__
        if isinstance(exc,ValueError) and str(exc).startswith("local server returned "):
            row["status"] = "rejected"
    row.update(request_s=CLOCK()-begin,first_ms=stamps[0] if stamps else None,
               inter_event_ms=[b-a for a,b in zip(stamps,stamps[1:])])
    return row


def trial(home,mode,index,item,local):
    rows = []
    boot = failure = None
    started = CLOCK()
    try:
        with ExitStack() as servers:
            for label, due in BUDGET.items():
                start = CLOCK()
                with TreeRSS(os.getpid()) as rss, Pulse() as pulse:
                    if label == "cold":
                        port,key,pid,boot = servers.enter_context(
                            server(home,MODEL,mode,32768,1,tuning=2,exact_cache=local))
                    rss.worker = pid
                    result = observe(port,key,item)
                    elapsed = CLOCK()-start
                reading = dict(**rss.coverage(),rss=max((n for _,n in rss.values),default=0),
                               host=distribution(pulse.delay))
                valid = limits(reading)
                rows.append(dict(phase=label,budget=due,elapsed=elapsed,reading=reading,eligible=valid,
                                 credit=int(valid and result["correct"] and elapsed<=due),**result))
    except Exception as exc:
        failure = type(exc).__name__
        for label in list(BUDGET)[len(rows):]:
            rows.append(dict(phase=label, budget=BUDGET[label], elapsed=None, status="unavailable",
                             eligible=False, correct=False, credit=0,wire=wire(item["body"])))
    return dict(arm=mode,index=index,boot_s=boot,rows=rows,cost_s=CLOCK()-started,error=failure)


def valid_answer(row,item):
    if row["status"] != "complete":
        return False
    calls = row["answer"]["calls"]
    ids = [x["id"] for x in calls]
    require(len(set(ids)) == len(ids) and all(ids) and 0 <= row["hits"] <= row["inputs"]
            and 0 < row["outputs"] <= 96 and 0 < row["request_s"] <= row["elapsed"],
            "invalid completion evidence")
    return grade(row["answer"],item)


def differences(values):
    return dict(n=len(values),differences=values,mean=statistics.mean(values) if values else None,
                paired_95=paired_interval(values) if len(values)==len(SCHEDULE) else None)


def analyze(records):
    cfg = records[0]["configuration"]
    build = cfg["build"]
    require(records[0]["id"] == identity(cfg) and records[-1] == {"verified_end":True}
            and build["commit"] == ENGINE_SHA and len(set(build["binaries"])) == 3
            and build["original"] == "f0317b7e8b85451bf527fe949dd1244202e726e39b95a9b536eecbd657025c07"
            and build["modified"] == "95d851bf7e277f2b5a467748716fcd633fcad848643a51c9be672a0c3317444e"
            and cfg["weights"] == WEIGHTS and cfg["slots"] == 1 and cfg["context"] == 32768
            and cfg["tuning"] == 2 and cfg["prefill"] == 256 and cfg["budgets"] == BUDGET
            and (cfg["rss"],cfg["host_ms"],cfg["max_gap"]) == (MEMORY,MAX_DELAY,MAX_SAMPLE_GAP)
            and len(records)==3+4*len(SCHEDULE),"incomplete study or settings drift")
    initial = records[1]["calibrated"]
    require(initial["count"]>0 and initial["bytes"]>0,"missing snapshot")
    history = {k:{s:[] for s in BUDGET} for k in LABELS}
    seen = set()
    for i, order in enumerate(SCHEDULE):
        draw, *runs = records[2+4*i:6+4*i]
        item = job(i,draw["seed"])
        require(draw["task"]==item and wire(item["body"]) not in seen,"repeated or altered request")
        seen.add(wire(item["body"]))
        for arm,run in zip(order,runs):
            require(run["arm"]==arm and run["index"]==i and run["start_cache"]==initial
                    and [x["phase"] for x in run["rows"]]==list(BUDGET),"missing controls")
            for row in run["rows"]:
                ok = valid_answer(row,item)
                valid = "reading" in row and limits(row["reading"])
                require(row["wire"]==wire(item["body"]) and row["budget"]==BUDGET[row["phase"]]
                        and row["correct"]==ok and row["eligible"]==valid
                        and row["credit"]==int(valid and ok and row["elapsed"]<=row["budget"]),
                        "incorrect credit, resource gate or request")
                history[arm][row["phase"]].append(row)
    report = dict(hardware=cfg["host"], calibration_s=records[1]["seconds"],
                  metrics={},comparisons={},promotion=False,tuning_payback=None)
    for arm in LABELS:
        for label,items in history[arm].items():
            report["metrics"][arm+"-"+label] = dict(
                scheduled=len(items),failures=sum(not v["correct"] for v in items),
                credited=sum(v["credit"] for v in items),eligible=sum(v["eligible"] for v in items),
                rejected=sum(v["status"]=="rejected" for v in items),
                late=sum(v["elapsed"] is not None and v["elapsed"]>v["budget"] for v in items),
                elapsed_s=distribution(v["elapsed"] for v in items),
                first_ms=distribution(v.get("first_ms") for v in items),
                intervals_ms=distribution(g for v in items for g in v.get("inter_event_ms",[])),
                request_s=distribution(v.get("request_s") for v in items),
                tokens_s=distribution(v["outputs"]/v["elapsed"] for v in items if v.get("outputs")),
                credits_s=distribution(v["credit"]/v["elapsed"] for v in items if v.get("elapsed")),
                peak_rss=distribution(v.get("reading",{}).get("rss") for v in items),
                host_p99_ms=distribution(v.get("reading",{}).get("host",{}).get("p99") for v in items))
    for old,new in (("stock","quiet"),("quiet","reflow"),("stock","reflow")):
        for label in BUDGET:
            pairs = list(zip(history[old][label],history[new][label]))
            def saved(field):
                return differences([a[field]-b[field] for a,b in pairs
                                    if a.get(field) is not None and b.get(field) is not None])
            def canonical(v):
                if "answer" in v:
                    return identity([v["answer"]["text"],[(x["name"],x["arguments"]) for x in v["answer"]["calls"]]])
            report["comparisons"][f"{old}-to-{new}-{label}"] = dict(
                saved_request_s=saved("request_s"),saved_first_ms=saved("first_ms"),saved_overall_s=saved("elapsed"),
                credited_change=differences([b["credit"]-a["credit"] for a,b in pairs]),
                lost_correct=sum(a["correct"] and not b["correct"] for a,b in pairs),
                same_usage=sum(a.get("inputs") is not None and a.get("inputs")==b.get("inputs")
                               and a.get("hits")==b.get("hits") for a,b in pairs),
                same_output=sum(canonical(a) is not None and canonical(a)==canonical(b) for a,b in pairs))
    return report


def experiment(home,output):
    require(isolation() and Library(home).load(MODEL)["sha256"] == WEIGHTS,"offline 4B weights required")
    build = json.loads(Path("build/control.json").read_bytes())
    require(build["binaries"]==list(map(digest,BINS)),"unexpected binary")
    work = home / "standalone"
    work.mkdir(mode=0o700)
    cache = private_dir(work/"kernels")
    cfg = dict(revision=os.environ.get("REFLOW_REVISION"),build=build,weights=WEIGHTS,
               host=cpu_name(),cpus=os.cpu_count(),kernel=platform.release(),device="cpu",vram=None,
               slots=1,context=32768,prefill=256,tuning=2,budgets=BUDGET,rss=MEMORY,
               host_ms=MAX_DELAY,max_gap=MAX_SAMPLE_GAP,filesystem="uncontrolled")
    with output.open("x") as file:
        def emit(record):
            print(json.dumps(record,separators=(",",":"),allow_nan=False),file=file,flush=True)
            os.fsync(file.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        begin = CLOCK()
        with server(home,MODEL,"stock",32768,1,tuning=2,exact_cache=cache):
            pass
        original = snapshot(cache)
        emit(dict(calibrated=original,seconds=CLOCK()-begin))
        for i,order in enumerate(SCHEDULE):
            seed = secrets.randbits(62)
            item = job(i,seed)
            emit(dict(seed=seed,task=item))
            for mode in order:
                local = copy_snapshot(cache, work/f"{mode}-{i}",original)
                record = trial(home,mode,i,item,local)
                emit(dict(start_cache=original,post_cache=snapshot(local),**record))
                print(i,mode,record["error"],[v["credit"] for v in record["rows"]],flush=True)
        emit(dict(verified_end=(isolation() and snapshot(cache)==original and build["binaries"]==list(map(digest,BINS))
                                and Library(home).load(MODEL)["sha256"]==WEIGHTS)))
    summary = analyze(list(map(json.loads,output.read_bytes().splitlines())))
    output.with_suffix(".summary.json").write_text(json.dumps(summary,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    experiment(private_dir(args.home.resolve()),args.output)
