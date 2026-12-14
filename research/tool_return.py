"""Exercise a complete two-lookup exchange on the three local streaming APIs."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import time

from reflow.client import post, status_at, strict_json
from reflow.engine import executable
from reflow.models import Library, digest
from reflow.protocols import PATHS, decode, payload, require
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .codex_pairs import TreeRSS, limits
from .measure import Pulse, distribution, identity
from .tool_order import ENGINES, MODEL, PLAN, WEIGHTS, WORK, exact, public_calls, verify_service

ROUNDS = 6
QUESTION = "Call lookup twice in order, first n=4 then n=7."
ASK = ("Return just JSON with integer fields first and second. Use the returned code "
       "from lookup(4) for first and the returned code from lookup(7) for second.")
SCHEMA = dict(type="object", additionalProperties=False, required=["first","second"],
              properties={k:{"type":"integer"} for k in ("first","second")})
SPEC = dict(PLAN, rounds=ROUNDS, study="return-results", question=QUESTION, followup=ASK,
            result_schema=SCHEMA, network="Linux loopback only", tuning_seconds=2)


def compact(value):
    return json.dumps(value, separators=(",",":"), allow_nan=False)


def draw(seed):
    require(type(seed) is int and 0 <= seed < 2**63, "invalid seed")
    rng = random.Random(seed)
    codes = rng.sample(range(100,1000), ROUNDS * 2)
    return [(api, codes[2*i:2*i+2]) for i in range(ROUNDS)
            for api in rng.sample(list(PATHS), len(PATHS))]


def followup(api, model, answer, codes):
    """Only bind synthetic results to two already validated calls. Never execute a tool."""
    calls = answer["calls"]
    require(exact(public_calls(answer), [4,7]), "unexpected calls")
    require(len(codes)==2 and all(type(v) is int and 100<=v<=999 for v in codes)
            and codes[0]!=codes[1], "invalid codes")
    results = [compact(dict(code=n)) for n in codes]
    body = payload(api, model, ASK, "schema", SPEC["output_cap"])
    original = dict(role="user",content=QUESTION)
    message = dict(role="assistant",content=answer["text"])
    last = dict(role="user",content=ASK)
    functions = [dict(name=t["name"],arguments=compact(t["arguments"])) for t in calls]
    if api == "chat":
        body["response_format"]["json_schema"]["schema"] = SCHEMA
        message["tool_calls"] = [dict(type="function",id=t["id"],function=f)
                                 for t,f in zip(calls,functions)]
        reply = [dict(role="tool",tool_call_id=t["id"],content=v) for t,v in zip(calls,results)]
        body["messages"] = [original,message,*reply,last]
    elif api == "responses":
        body["text"]["format"]["schema"] = SCHEMA
        records = [dict(type="function_call",call_id=t["id"],**f) for t,f in zip(calls,functions)]
        reply = [dict(type="function_call_output",call_id=t["id"],output=v) for t,v in zip(calls,results)]
        body["input"] = [original]+([message] if answer["text"] else [])+records+reply+[last]
    else:
        require(api=="messages", "unknown protocol")
        body["output_config"]["format"]["schema"] = SCHEMA
        blocks = [dict(type="text",text=answer["text"])] if answer["text"] else []
        blocks.extend(dict(type="tool_use",id=t["id"],name=t["name"],input=t["arguments"]) for t in calls)
        reply = [dict(type="tool_result",tool_use_id=t["id"],content=v) for t,v in zip(calls,results)]
        body["messages"] = [original,dict(role="assistant",content=blocks),
                            dict(role="user",content=reply+[dict(type="text",text=ASK)])]
    return body


def bindings(api, body, calls):
    """Independently recover the actual links and values from the outgoing history."""
    if api=="responses":
        uses = [(x["call_id"],x["name"],strict_json(x["arguments"])) for x in body["input"]
                if x.get("type")=="function_call"]
        pairs = [(x["call_id"],x["output"]) for x in body["input"] if x.get("type")=="function_call_output"]
    elif api=="chat":
        uses = [(x["id"],x["function"]["name"],strict_json(x["function"]["arguments"]))
                for x in body["messages"][1]["tool_calls"]]
        pairs = [(x["tool_call_id"],x["content"]) for x in body["messages"] if x["role"]=="tool"]
    else:
        require(api=="messages", "unknown protocol")
        uses = [(x["id"],x["name"],x["input"]) for x in body["messages"][1]["content"]
                if x["type"]=="tool_use"]
        pairs = [(x["tool_use_id"],x["content"]) for x in body["messages"][-1]["content"]
                 if x["type"]=="tool_result"]
    declared = [dict(id=cid,name=name,arguments=args) for cid,name,args in uses]
    require(public_calls(dict(calls=declared))==calls and
            [cid for cid,_,_ in uses]==[cid for cid,_ in pairs],"mismatched tool history")
    return [dict(id_hash=identity(cid),code=strict_json(v)["code"]) for cid,v in pairs]


def exchange(port, key, api, codes):
    row = dict(api=api, requests=[], calls=[], bindings=[], value=None, error=None)
    start = time.monotonic()

    def request(body):
        info = dict(body_hash=identity(body), http_status=None, queue_ms=None, complete=False)
        row["requests"].append(info)
        with closing(post(port,key,PATHS[api],body,timeout=SPEC["budget_s"],observation=info)) as events:
            response = decode(events,api)
        info["complete"]=True
        return response

    try:
        initial = request(payload(api, MODEL, QUESTION, "tools", SPEC["output_cap"]))
        row["calls"] = public_calls(initial)
        body = followup(api,MODEL,initial,codes)
        row["bindings"] = bindings(api,body,row["calls"])
        require([b["code"] for b in row["bindings"]]==codes, "changed codes")
        final = request(body)
        require(not final["calls"], "unexpected additional call")
        result = strict_json(final["text"])
        # Keep only the bounded synthetic result, never arbitrary model content.
        require(isinstance(result,dict) and set(result)==set(SCHEMA["required"])
                and all(type(n) is int and abs(n)<1000000 for n in result.values()), "unexpected result")
        row["value"] = [result["first"],result["second"]]
    except Exception as exc:
        row["error"] = type(exc).__name__
    return dict(row,elapsed_s=time.monotonic()-start)


def trial(home, engine, jobs, config):
    rows = []
    state = dict(engine=engine, ready_s=None, reading=None, stable=False, error=None, rows=rows)
    try:
        with server(home,MODEL,"product",WORK.context,1,portable=engine=="llama",
                    tuning=None if engine=="llama" else SPEC["tuning_seconds"]) as (port,key,pid,ready):
            state["ready_s"]=ready
            first=status_at(port,key)
            verify_service(first,config,engine)
            meter=TreeRSS(os.getpid())
            meter.worker=pid
            with meter as memory, Pulse() as pulse:
                for api,codes in jobs:
                    rows.append(exchange(port,key,api,codes))
            state["reading"]=dict(**memory.coverage(),rss=max((n for _,n in memory.values),default=0),
                                  host=distribution(pulse.delay))
            last=status_at(port,key)
            verify_service(last,config,engine)
            require(first["session"]==last["session"] and isolation(),"session changed")
            state["stable"]=True
    except Exception as exc:
        state["error"]=type(exc).__name__
    for api,_ in jobs[len(rows):]:
        rows.append(dict(api=api,requests=[],calls=[],bindings=[],value=None,error="Unavailable",elapsed_s=None))
    return state


def run(home, path):
    def pins():
        return {e:digest(executable(e)) for e in ENGINES}
    def verified():
        return isolation() and Library(home).load(MODEL)["sha256"]==WEIGHTS
    require(verified(),"bad launch")
    cfg=dict(SPEC,revision=os.environ["REFLOW_REVISION"],host=cpu_name(),cpus=os.cpu_count(),binaries=pins())
    with path.open("x",encoding="ascii",newline="\n") as out:
        def emit(data):
            print(compact(data),file=out,flush=True)
            os.fsync(out.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        seed=secrets.randbits(63)
        jobs=draw(seed)
        emit(dict(draw=seed))
        for e in ENGINES:
            emit(dict(worker=trial(home,e,jobs,cfg)))
        emit(dict(verified_end=bool(verified() and cfg["binaries"]==pins())))


def grade(records):
    def positive(n):
        return type(n) in (int,float) and math.isfinite(n) and n>0
    require(len(records)==5 and records[-1]["verified_end"] is True,"incomplete trial")
    cfg=records[0]["configuration"]
    require(all(cfg[k]==v for k,v in SPEC.items()) and records[0]["id"]==identity(cfg)
            and re.fullmatch("[a-f0-9]{40}",cfg["revision"]) and cfg["host"] not in ("","unknown")
            and type(cfg["cpus"]) is int and cfg["cpus"]>0 and set(cfg["binaries"])==set(ENGINES)
            and len(set(cfg["binaries"].values()))==2
            and all(re.fullmatch("[a-f0-9]{64}",v) for v in cfg["binaries"].values()),"manifest changed")
    jobs=draw(records[1]["draw"])
    report={}
    for arm,record in zip(ENGINES,records[2:4],strict=True):
        worker=record["worker"]
        rows=worker["rows"]
        require(arm==worker["engine"] and len(rows)==len(jobs),"missing tasks")
        eligible=bool(worker["stable"] is True and worker["error"] is None and positive(worker["ready_s"])
                      and worker["reading"] and limits(worker["reading"]))
        stats={api:dict(offers=0,ordered=0,structured=0,correct=0,credit=0) for api in PATHS}
        requests=[]
        for row,(api,codes) in zip(rows,jobs,strict=True):
            group=stats[api]
            group["offers"]+=1
            queries=row["requests"]
            requests.extend(queries)
            require(row["api"]==api and 0<=len(queries)<=2,"changed protocol or request count")
            if not queries:
                require(not eligible and row["elapsed_s"] is None and row["error"]=="Unavailable"
                        and not row["calls"] and not row["bindings"] and row["value"] is None,
                        "unexplained missing attempt")
                continue
            require(queries[0]["body_hash"]==identity(payload(api,MODEL,QUESTION,"tools",SPEC["output_cap"]))
                    and positive(row["elapsed_s"]),"changed first prompt")
            for q in queries:
                require(re.fullmatch("[a-f0-9]{64}",q["body_hash"]) and type(q["complete"]) is bool
                        and (not q["complete"] or q["http_status"]==200 and type(q["queue_ms"]) in (float,int)
                             and 0<=q["queue_ms"]<=1000*row["elapsed_s"]+1),"invalid response")
            ordered=queries[0]["complete"] and exact(row["calls"],[4,7])
            group["ordered"]+=int(ordered)
            require(queries[0]["complete"] or not row["calls"],"unverified first answer")
            if len(queries)==2:
                require(ordered and row["bindings"]==[
                    dict(id_hash=t["id_hash"],code=n) for t,n in zip(row["calls"],codes)],
                    "wrong or reordered tool results")
            else:
                require(not row["bindings"],"unexpected results")
            value=row["value"]
            if value is None:
                require(row["error"],"missing result")
                continue
            require(len(queries)==2 and queries[1]["complete"] and row["error"] is None
                    and type(value) is list and len(value)==2
                    and all(type(n) is int and abs(n)<1000000 for n in value),
                    "unverified response")
            group["structured"]+=1
            correct=value==codes
            group["correct"]+=int(correct)
            group["credit"]+=int(correct and eligible and row["elapsed_s"]<=SPEC["budget_s"])
        report[arm]=dict(eligible=eligible,by_api=stats,requests=len(requests),
                         rejected=sum(q["http_status"] not in (None,200) for q in requests),
                         late=sum((r["elapsed_s"] or 0)>SPEC["budget_s"] for r in rows),
                         unavailable=sum(not r["requests"] for r in rows),
                         incomplete=sum(not q["complete"] for q in requests),
                         elapsed_s=distribution(r["elapsed_s"] for r in rows),
                         queue_ms=distribution(q["queue_ms"] for q in requests))
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--home",type=Path)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    if args.home:
        run(args.home.resolve(strict=True),args.output)
    result=grade(list(map(strict_json,args.output.read_bytes().splitlines())))
    print(json.dumps(result,sort_keys=True,indent=2))
    if args.home and any(r["credit"]!=ROUNDS for m in result.values() for r in m["by_api"].values()):
        raise SystemExit("one or more exchanges missed credit")
