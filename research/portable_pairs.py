"""Repeat fresh-procedure tool calls on the native portable ARM worker."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import asdict
import itertools
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import sys
import time

from reflow.client import strict_json
from reflow.protocols import PATHS, decode, payload, require
from . import portable_routes as p
from .hint_check import excluded
from .measure import identity, distribution, paired_interval, file_hash
from .repeat_calls import exact_interval

ARMS=("default","plain")
PROFILE=p.Workload(4096,2,512)
NAME="q4local"
SPEC=dict(model=NAME,weights=p.MODEL,context=4096,parallel=2,prefill=512,threads=[1,4],
          deadline_s=90,max_rss=2<<30,host_ms=50,device="cpu",transport="handler",
          rounds=6,panels=2,protocols=list(PATHS),offers=144)


def draw(seed):
    require(type(seed) is int and 0<=seed<2**63,"invalid seed")
    rng=random.Random(seed)
    used=excluded(True)
    a,b=[rng.sample([pair for pair in itertools.permutations(domain,2) if (name,pair) not in used],18)
         for name,domain in (("find_item",range(1,10)),("lookup",range(10,100)))]
    for panel in range(2):
        for i in range(6):
            order=list(PATHS)
            rng.shuffle(order)
            for j,api in enumerate(order):
                short=(i+panel)%2==0
                name="find_item" if short else "lookup"
                x,y=(a if short else b)[panel*9+(i//2)*3+j]
                body=payload(api,NAME,f"Call {name} twice in order, first n={x} then n={y}.","tools")
                tool=body["tools"][0]
                tool.get("function",tool)["name"]=name
                if api=="messages":
                    body["tool_choice"]["name"]=name
                for arm in ARMS[::1 if (i//2+list(PATHS).index(api)+panel+int(not short))%2==0 else -1]:
                    yield dict(panel=panel,round=i,api=api,name=name,expected=[x,y],arm=arm,request=identity(body)),body


def run(home,probe,ledger):
    options=dict(bin_dir=probe.parent/"reflow/bin",threads=1,batch_threads=4)
    info=p.Library(home).load(NAME)
    require(sys.platform=="darwin" and info["sha256"]==p.MODEL and info["engine"]=="llama",
            "use the licensed Apple CPU profile")
    require(p.describe(home,NAME,PROFILE,"cpu",**options)["fit"]=="likely","insufficient headroom")
    def inputs():
        return dict(binary=file_hash(probe),weights=file_hash(p.Library(home).path(NAME)),
                    driver=file_hash(Path(__file__)),support=file_hash(Path(p.__file__)),
                    cpp=file_hash(Path(p.__file__).with_suffix(".cpp")))
    initial=inputs()
    with ledger.open("x",encoding="ascii",newline="\n") as file:
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=file,flush=True)
            os.fsync(file.fileno())
        emit(dict(configuration=SPEC,inputs=initial,exclusions=identity(sorted(excluded(True)))))
        seed=secrets.randbits(63)
        tasks=list(draw(seed))
        emit(dict(seed=seed,plan=identity(tasks)))
        for index,(case,body) in enumerate(tasks):
            serve_pair(home,info,probe,options,case,body,emit,index)
        emit(dict(verified_end=initial==inputs()))


def serve_pair(home,info,probe,options,case,body,emit,index):
    import resource
    rows=[]
    phase,attempted,ready="launch",0,None
    start=origin=time.monotonic()
    try:
        with p.Pulse() as timer:
            origin=start=time.monotonic()
            with p.handlers(home,info,probe,PROFILE,options,plain=case["arm"]=="plain") as (stream,ready):
                for i in range(2):
                    phase=("first","repeat")[i]
                    row={"phase":phase}
                    attempted+=1
                    try:
                        with closing(stream.request(case["api"],body)) as events:
                            output=decode(events,case["api"])
                        calls=output["calls"]
                        row.update(text=identity(output["text"]),ids=[identity(c["id"]) for c in calls],
                                   functions=[c["name"]==case["name"] for c in calls],
                                   arguments=[c["arguments"]["n"] if set(c["arguments"])=={"n"} and
                                              type(c["arguments"]["n"]) is int else None for c in calls])
                    except (ValueError,KeyError,TypeError,IndexError) as exc:
                        row.update(error=type(exc).__name__)
                    now=time.monotonic()
                    rows.append(dict(row,elapsed_s=now-origin,call=stream.calls[i]))
                    origin=now
                phase="shutdown"
            wall=time.monotonic()-origin+sum(r["elapsed_s"] for r in rows)
    except Exception as exc:
        # Keep completed answers even if the second request or shutdown failed.
        # Persist no exception text, worker arguments, credentials or local paths.
        now=time.monotonic()
        emit(dict(stopped=index,case=case,rows=rows,ready_s=ready,phase=phase,
                  exception=type(exc).__name__,wall_s=now-start,failure_elapsed_s=now-origin,
                  attempted=attempted,unattempted=SPEC["offers"]-2*index-attempted,
                  unscored=SPEC["offers"]-2*index))
        raise
    emit(dict(case=case,rows=rows,ready_s=ready,wall_s=wall,wake_ms=distribution(timer.delay),
              wake_sum_ms=math.fsum(timer.delay),
              child_high_water=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss))


def correct(case,row):
    ids=row.get("ids",[])
    return bool("error" not in row and row.get("functions")==[True,True]
                and all(v is True for v in row["functions"]) and
                row["arguments"]==case["expected"] and all(type(n) is int for n in row["arguments"])
                and len(ids)==len(set(ids))==2 and all(re.fullmatch("[0-9a-f]{64}",t) for t in ids))


def positive(value):
    return type(value) in (int,float) and 0<value<math.inf


def mixed_guard(rows,inputs):
    """Require the separate three mixed rounds from the same alternate build."""
    if rows is None:
        return False
    require(len(rows)==39,"incomplete mixed guard")
    header,ready,*offers,end=rows
    original=header["inputs"]
    require(header["setting"]=="plain" and header["transport"]=="handler" and header["http"] is False
            and header["device"]=="cpu" and header["model"]==NAME and header["threads"]==SPEC["threads"]
            and header["plan"]["fit"]=="likely" and identity(header["plan"]["workload"])==identity(asdict(PROFILE))
            and all(original[a]==inputs[b] for a,b in (("model","weights"),("source","cpp"),
                                                       ("binary","binary"),("driver","support")))
            and positive(ready["ready_s"]) and end["stable"] is True, "mismatched mixed guard")
    if not (0<end["process_peak_rss"]<=SPEC["max_rss"] and 0<=end["host_wake_ms"]["p99"]<=SPEC["host_ms"]):
        return False
    expected=identity(dict(text="6",calls=[]))
    prompts={"text":"Answer with the single digit 6 and no other text.",
             "schema":"Return a JSON object with integer n equal to 7.",
             "tools":"Call lookup twice in order, first n=4 then n=7.",
             "cancel":"Count from one to one hundred in words."}
    order=[(i,api,list(prompts)[(i+j+k)%4]) for i in range(3) for k in range(4) for j,api in enumerate(PATHS)]
    for (i,api,mode),item in zip(order,offers,strict=True):
        require((item["round"],item["api"],item["mode"])==(i,api,mode),"changed mixed order")
        if item["passed"] is not True or "error" in item:
            return False
        kinds=[mode]
        if mode=="cancel":
            if not (item["first_correct"] is True and item["initial"]==item["after"]==expected):
                return False
            kinds=["text","cancel","text"]
        for kind,call in zip(kinds,item["calls"],strict=True):
            body=payload(api,NAME,prompts[kind],"text" if kind=="cancel" else kind)
            require(call["request"]==identity(body),"different mixed request")
            if not (call["closed"] is (kind=="cancel") and call["status"]==200 and positive(call["elapsed_s"])
                    and call["events"]>0 and call["chunks"]>0):
                return False
    return True


def grade(rows,*,mixed=None):
    from .repeat_calls import covered
    require(len(rows)==75 and rows[-1]["verified_end"] is True and
            identity(rows[0]["configuration"])==identity(SPEC) and
            rows[0]["exclusions"]==identity(sorted(excluded(True))) and
            rows[0]["inputs"]["weights"]==p.MODEL,"different inputs or incomplete measurement")
    require(set(rows[0]["inputs"])=={"weights","binary","driver","support","cpp"} and
            all(re.fullmatch("[a-f0-9]{64}",v) for v in rows[0]["inputs"].values()),"invalid binary identity")
    tasks=list(draw(rows[1]["seed"]))
    require(identity(tasks)==rows[1]["plan"],"changed order")
    groups={n:{arm:[] for arm in ARMS} for n in range(2)}
    peak=0
    seen=set()
    for (case,_),item in zip(tasks,rows[2:-1],strict=True):
        require(identity(case)==identity(item["case"]) and len(item["rows"])==2,"unpaired request")
        header=item["child_high_water"]
        require(type(header) is int and header>0 and header>=peak and positive(item["ready_s"]) and positive(item["wall_s"])
                and item["wall_s"]+.000001>=sum(r["elapsed_s"] for r in item["rows"]),"invalid worker record")
        peak=header
        waits=item["wake_ms"]
        delay=item["wake_sum_ms"]
        span=waits["n"]*.05+delay/1000
        eligible=(header<=SPEC["max_rss"] and covered(waits,item["wall_s"])
                  and waits["p99"]<=SPEC["host_ms"] and waits["n"]*waits["min"]<=delay<=waits["n"]*waits["max"]
                  and abs(span-item["wall_s"])<=.05+waits["max"]/1000)
        for j,r in enumerate(item["rows"]):
            obs=r["call"]
            require(obs["request"]==case["request"] and r["phase"]==("first","repeat")[j]
                    and positive(obs["elapsed_s"]) and positive(r["elapsed_s"])
                    and obs["elapsed_s"]+(0 if j else item["ready_s"])<=r["elapsed_s"]+.000001,
                    "changed request or clock")
            transport=(type(obs.get("status")) is int and obs["status"]==200 and obs["closed"] is False
                       and type(obs["events"]) is int and obs["events"]>0 and type(obs["chunks"]) is int
                       and obs["chunks"]>0 and "error" not in r)
            answer=bool(transport and correct(case,r))
            groups[case["panel"]][case["arm"]].append(dict(round=case["round"],name=case["name"],
                        phase=r["phase"],api=case["api"],question=case["request"],answer=answer,
                        credit=answer and eligible and r["elapsed_s"]<=SPEC["deadline_s"],
                        eligible=eligible,elapsed=r["elapsed_s"],transport=transport,
                        one=r.get("arguments")==case["expected"][:1] and r.get("functions")==[True]))
        seen.add((case["name"],tuple(case["expected"])))
    require(len(seen)==36,"repeated task")
    panels=[]
    for arms in groups.values():
        scores={}
        for arm,group in arms.items():
            def summary(selection):
                return dict(count=len(selection),correct=sum(r["answer"] for r in selection),
                            credited=sum(r["credit"] for r in selection),
                            first_only=sum(r["one"] for r in selection),
                            late=sum(r["elapsed"]>SPEC["deadline_s"] for r in selection),
                            invalid=sum(not r["eligible"] for r in selection),
                            incomplete=sum(not r["transport"] for r in selection),
                            latency_s=distribution(r["elapsed"] for r in selection))
            scores[arm]={k:summary([r for r in group if k in ("all",r["phase"],r["name"],r["api"])])
                         for k in ("all","first","repeat","find_item","lookup",*PATHS)}
        delta=[0]*6
        quality=credit=0
        for a,b in zip(arms["default"],arms["plain"],strict=True):
            require(a["question"]==b["question"] and a["phase"]==b["phase"],"unpaired arms")
            quality+=int(a["answer"] and not b["answer"])
            credit+=int(a["credit"] and not b["credit"])
            if a["phase"]=="first":
                delta[a["round"]]+=int(b["credit"])-int(a["credit"])
        panels.append(dict(scores=scores,delta=delta,lost_correct=quality,lost_credit=credit,
                           paired_95=paired_interval(delta),paired_97_5=exact_interval(delta)))
    guard=mixed_guard(mixed,rows[0]["inputs"])
    eligible=guard and all(min(panel["paired_95"][0],panel["paired_97_5"][0])>0
                 and not panel["lost_correct"] and not panel["lost_credit"]
                 and all(not any(panel["scores"][arm]["all"][k] for k in ("invalid","incomplete","late"))
                         for arm in ARMS) and panel["scores"]["plain"]["all"]["correct"]==36
                 for panel in panels)
    return dict(panels=panels,questions=len(seen),offers=144,peak_child=peak,gpu=False,
                service_speedup=False,default_change=False,eligible_for_opt_in_review=eligible)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger",type=Path)
    parser.add_argument("--home",type=Path)
    parser.add_argument("--probe",type=Path)
    parser.add_argument("--mixed",type=Path,help="alternate mixed-suite ledger required for opt-in review")
    args=parser.parse_args()
    if args.home or args.probe:
        require(args.home and args.probe,"both the home and the trusted probe are required")
        run(args.home.resolve(),args.probe.resolve(),args.ledger)
    guard=list(map(strict_json,args.mixed.read_bytes().splitlines())) if args.mixed else None
    print(json.dumps(grade(list(map(strict_json,args.ledger.read_bytes().splitlines())),mixed=guard),sort_keys=True,indent=2))
