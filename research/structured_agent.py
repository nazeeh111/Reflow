"""Check Codex tool access while requesting a structured final answer on the local worker."""
from __future__ import annotations

import argparse
import asyncio
from functools import partial
import json
import os
from pathlib import Path
import platform
import time

from reflow.client import strict_json
from reflow.models import Library, private_dir, digest
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from . import code_tasks as code
from .codex_pairs import BINS, CODEX, MODEL, WEIGHTS, FrozenStart, run_trial, limits, completion, sha
from .frozen import copy_snapshot, snapshot
from .measure import identity
from .protocols import require

QUESTION=("Use local tools to read limits.py and run python3 -B check.py in this folder. "
          "One comparison has an equality-boundary bug. Do not edit files. "
          "Reply only with a JSON object containing three string fields. Set ticket to the ticket value, "
          "function to the failing function name and operator to the corrected operator (<, <=, > or >=).")
SCHEMA=dict(type="object",additionalProperties=False,required=["ticket","function","operator"],
            properties={"ticket":{"type":"string"},"function":{"type":"string"},
                        "operator":{"type":"string","enum":list(code.OPS)}})
FORMAT=dict(type="json_schema",strict=True,name="codex_output_schema",schema=SCHEMA)
ARMS=("prompt","schema")
PILOT=1042001
PLAN=dict(code.SPEC,question_sha256=sha(QUESTION),rounds=1,study="structured-pilot",schema=SCHEMA)


def expected(answer):
    return dict(zip(("ticket","function","operator"),answer.split("/"),strict=True))


def evidence(transcript,index,seed):
    answer,final,events=code.observed_turn(transcript,index,seed)
    target=expected(answer)
    try:
        obj=strict_json(final)
    except (ValueError,RecursionError):
        obj=None
    valid=bool(type(obj) is dict and set(obj)==set(target)
               and all(type(v) is str for v in obj.values()) and obj["operator"] in code.OPS)
    return dict(events,expected_sha256=identity(target),actual_sha256=identity(obj if valid else None),
                final_text_sha256=sha(final),schema_valid=valid,
                field_sha256={k:sha(v) for k,v in obj.items()} if valid else {})


class Start(FrozenStart):
    """Normalize the original CLI metadata before restoring the CLI's exact format option."""
    def __init__(self):
        super().__init__(QUESTION)
        self.records=[]

    def apply(self,message,first):
        plain=message.copy()
        controls=plain.pop("text",None)
        base=super().apply(plain,first)
        actual=dict(base,text=controls) if controls is not None else base
        self.records.append(dict(base_sha256=identity(base),text_sha256=identity(controls),
                                 request=identity(actual),first=first))
        return actual

    def record(self,trial):
        wire=[c for row in trial["rows"] for c in row["calls"]]
        require(len(wire)==len(self.records),"missing gateway record")
        for call,seen in zip(wire,self.records):
            require(call["request"]==seen["request"],"different outgoing request")
            call.update(seen)
        self.records.clear()


def experiment(home,binary,path):
    require(isolation() and digest(binary)==CODEX and Library(home).load(MODEL)["sha256"]==WEIGHTS,
            "unverified offline test")
    root=home/"structured"
    root.mkdir(mode=0o700)
    client=private_dir(root/"client")
    cache=private_dir(root/"snapshot")
    worker=digest(BINS[-1])
    cfg=dict(PLAN,revision=os.environ["REFLOW_REVISION"],hardware=cpu_name(),cpu_count=os.cpu_count(),
             kernel=platform.release(),worker=worker)
    with path.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        start=time.monotonic()
        with server(home,MODEL,"reflow",32768,1,tuning=2,exact_cache=cache):
            pass
        original=snapshot(cache)
        emit(dict(calibrated=original,seconds=time.monotonic()-start))
        folder=private_dir(root/"case")
        emit(dict(code_draw=0,seed=PILOT,input_sha256=code.prepare(folder,0,PILOT)))
        first=Start()
        for arm in ARMS:
            kernels=copy_snapshot(cache,root/arm,original)
            fn=partial(code.exercise,question=QUESTION,schema=SCHEMA if arm=="schema" else None,parse=evidence)
            trial=asyncio.run(run_trial(home,binary,client,(folder,0,PILOT),kernels,0,arm,worker,first,
                                        exercise_fn=fn))
            first.record(trial)
            emit(dict(trial,initial_cache=original))
        emit(dict(verified_end=isolation() and digest(binary)==CODEX and snapshot(cache)==original and
                  digest(BINS[-1])==worker and Library(home).load(MODEL)["sha256"]==WEIGHTS))


def review(data):
    require(len(data)==6 and data[-1]=={"verified_end":True},"incomplete development run")
    cfg=data[0]["configuration"]
    require(data[0]["id"]==identity(cfg) and all(cfg[k]==v for k,v in PLAN.items()),"changed settings")
    files,*_,answer=code.generate(0,PILOT)
    target=expected(answer)
    require(data[2]==dict(code_draw=0,seed=PILOT,input_sha256=identity(files)),"wrong fixture")
    rows=[]
    initial=set()
    for arm,trial in zip(ARMS,data[3:5],strict=True):
        require(trial["run"]==arm and trial["index"]==0 and trial["initial_cache"]==data[1]["calibrated"]
                and len(trial["rows"])==2,"wrong arm")
        for phase,row in zip(("cold","warm"),trial["rows"]):
            calls,task=row["calls"],row["result"]
            require(row["phase"]==phase and row["budget"]==code.BUDGET[phase],"wrong phase")
            if calls:
                initial.add(calls[0]["base_sha256"])
            fmt=identity({"format":FORMAT} if arm=="schema" else None)
            present=bool(calls and all(c["first"]==(i==0) and c["text_sha256"]==fmt and
                        (c["base_sha256"]==c["request"])==(arm=="prompt") for i,c in enumerate(calls)))
            if "error" not in task:
                ok=task["schema_valid"] and task["field_sha256"]=={k:sha(v) for k,v in target.items()}
                require(task["worker_sha256"]==cfg["worker"] and task["input_sha256"]==identity(files)
                        and task["expected_sha256"]==identity(target)
                        and (task["actual_sha256"]==identity(target))==ok,"inconsistent answer")
            passed=code.correct(task) and completion(task,calls)
            eligible=bool(row.get("reading") and limits(row["reading"]))
            require(task["correct"]==code.correct(task) and passed==row["correct"] and
                    eligible==row["eligible"] and row["credit"]==int(passed and eligible and
                    row["elapsed"]<=row["budget"]),"grade mismatch")
            commands=[c for c in task.get("commands",[]) if c["ok"]]
            rows.append(dict(arm=arm,phase=phase,calls=len(calls),format_verified=present,
                             http=[c.get("status") for c in calls],command_count=len(commands),
                             read=any(c["read"] for c in commands),ran=any(c["reproduced"] for c in commands),
                             valid=task.get("schema_valid",False),error=task.get("error"),correct=passed,
                             credited=row["credit"],eligible=eligible,elapsed_s=row["elapsed"]))
    return dict(pilot=True,first_matched=len(initial)==1 and all(r["calls"] for r in rows),
                rows=rows,serving_gain=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path)
    p.add_argument("--home",type=Path)
    p.add_argument("--codex",type=Path)
    args=p.parse_args()
    if args.home or args.codex:
        require(args.home and args.codex,"need home and client")
        experiment(args.home.resolve(),args.codex.resolve(),args.ledger)
    report=review(list(map(strict_json,args.ledger.read_bytes().splitlines())))
    print(json.dumps(report,indent=2,sort_keys=True))
    if args.home and not (report["first_matched"] and all(
            r["format_verified"] and r["http"] and all(t==200 for t in r["http"])
            and not r["error"] for r in report["rows"])):
        raise SystemExit("incomplete pilot")
