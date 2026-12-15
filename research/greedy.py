"""Register fresh paired assignments and check the observed Responses controls."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import time

from reflow.client import strict_json
from reflow.protocols import require
from . import matched_turn, project_check as project
from .greedy_gateway import CONTROLS, ECHO
from .measure import distribution, identity


def configure(folder, group, step, *, paired=False):
    """Keep temporary prompt templates in the private job directory only."""
    path=folder/str(step)
    with path.open("x", encoding="ascii") as f:
        json.dump(dict(record=group["order"][0]==step, paired=paired, commands=[
            " ".join(project.command(t["context"],t["slots"])) for t in group["tasks"]]),f)
    return path


STUDY = "codex-greedy"
STUDIES = (STUDY,matched_turn.STUDY)
PRIOR = {"a": "e351e7ffe9486598d4c5e7db5e4554845a32877b7cbf252cdb11050d5d50327e",
         "b": "8a874266d1975c3197069d1678af42a9d3647c19864255e5e769647572ee21ed"}


def register(path):
    """Run as a CI step before model preparation. No API credential reaches inference."""
    from tools.qualification import assignments
    sha=os.environ["GITHUB_SHA"]
    study,panel=os.environ["EXPERIMENT"].rsplit("-",1)
    require(study in STUDIES,"unknown planner study")
    require(os.environ["GITHUB_RUN_ATTEMPT"]=="1" and panel in ("a","b"),"need a first attempt")
    deadline=time.monotonic()+600
    while True:
        try:
            ids=assignments(sha,study)
            break
        except ValueError:
            if time.monotonic()>=deadline:
                raise
            time.sleep(10)
    require(ids[panel]==int(os.environ["GITHUB_RUN_ID"]),"wrong original dispatch")
    record=dict(revision=sha,assignments=ids,registered_ms=time.time_ns()//1_000_000)
    with path.open("x",encoding="ascii") as f:
        print(json.dumps(record,sort_keys=True),file=f,flush=True)
        os.fsync(f.fileno())
    print("::notice::Planner assignments",ids["a"],ids["b"],"registered",record["registered_ms"])


def check_registration(record,sha,panel,run,when,study=STUDY):
    require(study in STUDIES,"unknown study")
    ids=record["assignments"]
    require(set(record)=={"revision","assignments","registered_ms"} and record["revision"]==sha
            and set(ids)=={"a","b"} and type(ids["a"]) is type(ids["b"]) is int
            and 0<ids["a"]<ids["b"] and ids[panel]==run
            and type(record["registered_ms"]) is type(when) is int and 0<record["registered_ms"]<when,
            "late or incorrect registration")
    return int(identity([study,sha,ids])[:15],16)


def draw(seed,panel,study=STUDY):
    from .agent_steps import EARLIER, ROUNDS, STEPS
    require(type(seed) is int and 0<=seed<2**60 and panel in ("a","b"),"bad assigned draw")
    if study==matched_turn.STUDY:
        return matched_turn.draw(seed,panel)
    require(study==STUDY,"unknown cohort")
    rng=random.Random(seed)
    prior=list(EARLIER)
    for side,h in PRIOR.items():
        body=(Path(__file__).resolve().parents[1]/"evidence/agent"/f"codex-steps-{side}.jsonl").read_bytes()
        require(hashlib.sha256(body).hexdigest()==h,"changed exclusions")
        prior.extend((t["context"],t["slots"]) for g in strict_json(body.splitlines()[3])["draw"] for t in g["tasks"])
    seen={c for c,_ in prior}
    values={project.expected(c,s) for c,s in prior}
    sample={}
    for slots in (2,1,4):
        available=[b for b in range(5,33) if project.expected(b*256,slots) not in values]
        require(len(available)>=ROUNDS,"exhausted new values")
        for i,b in enumerate(rng.sample(available,ROUNDS)):
            context=rng.choice([c for c in range(256*(b-1)+1,256*b+1) if c not in seen])
            seen.add(context)
            values.add(project.expected(context,slots))
            sample[i,slots]=dict(context=context,slots=slots,question=project.sha(project.question(context,slots)))
    return [dict(index=i,tasks=[sample[i,n] for n in project.SLOTS],
                 order=list(STEPS[::1 if (i+int(panel=="b"))%2==0 else -1])) for i in range(ROUNDS)]


def valid_call(c):
    def number(v):
        return type(v) in (float,int) and 0<=v<math.inf
    def echoed(fields):
        return isinstance(fields,dict) and set(fields)==set(ECHO) and all(
            number(fields[k]) and fields[k]==CONTROLS[k] for k in ECHO)
    if not (c["invalid"] is False and type(c["status"]) is int and c["status"]==200 and identity(c["controls"])==identity(CONTROLS)
            and echoed(c["created"]) and echoed(c["completed"]) and c["supplied"]==[]
            and all(isinstance(c[k],str) and re.fullmatch("[0-9a-f]{64}",c[k])
                    for k in ("wire","client_hash","input_hash","tools_hash"))):
        return False
    stamps=[c[k] for k in ("queue_ms","first_ms","terminal_ms","elapsed_ms")]
    gap=c["max_gap_ms"]
    return (all(number(x) for x in stamps) and stamps[0]<=stamps[1]+.001 and stamps[1]<=stamps[2]<=stamps[3]
            and all(type(c[k]) is int for k in ("events","input_tokens","cached_tokens","output_tokens"))
            and c["events"]>0 and 0<=c["cached_tokens"]<=c["input_tokens"] and c["input_tokens"]>0
            and 0<c["output_tokens"]<=CONTROLS["max_output_tokens"]
            and (gap is None if c["events"]==1 else number(gap) and gap<=stamps[2]-stamps[1]+1e-6))


def confirmed(row):
    calls=row["calls"]
    counters=row["counters"]
    task=row["request"]
    command=identity(" ".join(project.command(task["context"],task["slots"])))
    return bool(len(calls)==counters["responses_started"]==counters["responses_completed"]>=2
                and (task["context"]<=8192 or matched_turn.confirmed(calls,task))
                and all(valid_call(c) and c["command"]==command and c["first"] is (n==0)
                        and c["elapsed_ms"]<=row["reading"]["elapsed_s"]*1000+.001 for n,c in enumerate(calls))
                # Only one admission can hold the worker at once. Client reads
                # before admission can overlap. The queue header rounds to 1 us.
                and sum(max(0,c["terminal_ms"]-c["queue_ms"]) for c in calls)
                    <=row["reading"]["elapsed_s"]*1000+.001*len(calls))


def streams(rows,metrics):
    """Separate calls from tasks and preserve the incomplete-call denominator."""
    totals={}
    offered=[row for row in rows if "task" in row]
    for cap in (256,512):
        tasks=[row for row in offered if row["task"][1]==cap]
        calls=[c for r in tasks for c in r["calls"]]
        valid=[c for c in calls if valid_call(c)]
        totals[str(cap)]=dict(calls=len(calls),verified_calls=len(valid),verified_tasks=sum(map(confirmed,tasks)),
            omitted_by_client=sum(c["supplied"]==[] for c in calls),
            input_tokens=sum(c["input_tokens"] for c in valid),cached_tokens=sum(c["cached_tokens"] for c in valid),
            output_tokens=sum(c["output_tokens"] for c in valid),
            output_tokens_per_s=sum(c["output_tokens"] for c in valid)/metrics[str(cap)]["wall_s"],
            **{k:distribution(c[k] for c in valid) for k in ("queue_ms","first_ms","max_gap_ms","terminal_ms")})
    paired={}
    for row in offered:
        i,cap,n=row["task"]
        paired.setdefault((i,n),{})[cap]=row["calls"]
    equality={}
    for name,keys in (("first_client_inputs",("client_hash",)),("first_wires",("wire",)),
                      ("first_inputs",("input_hash","tools_hash")),("first_usage",("input_tokens","cached_tokens")),
                      ("all_wires",("wire",)),("all_usage",("input_tokens","output_tokens","cached_tokens"))):
        def signature(seq):
            part=seq[:1] if name.startswith("first") else seq
            if not all(valid_call(c) for c in part):
                return None
            return [tuple(c[k] for k in keys) for c in part]
        equality[name]=sum(bool(pair[256] and pair[512] and signature(pair[256]) is not None
                                and signature(pair[256])==signature(pair[512]))
                           for pair in paired.values())
    return dict(settings=totals,matched_tasks=equality)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--register",type=Path,required=True)
    register(ap.parse_args().register)
