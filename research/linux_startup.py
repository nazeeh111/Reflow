"""Same-host startup diagnostics after an independent untouched Linux installer test."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import math
import os
import re
from pathlib import Path
import secrets
import time

from reflow.client import strict_json
from reflow.engine import executable
from reflow.models import Library, private_dir, digest
from reflow.protocols import PATHS, payload, require
from reflow.server import Gateway, MAX_HEADER, route
from tools.installed import interruption_checks
from tools.live import cpu_name, server
from tools.release import verify_integrity
from tools.offline_codex import isolation
from .frozen import snapshot
from .linux_calls import WORKERS, SPEC
from .measure import distribution, identity
from .platform_calls import ask, correct, valid_call_ids

APP=Path("/usr/lib/reflow/reflow")
MODEL=SPEC["model"]


def sequence(index):
    """Balance thread order by host. Only the second launch reuses each directory."""
    require(type(index) is int and 1<=index<=4, "unknown host assignment")
    for limit in ((None,2) if index%2 else (2,None)):
        for cached in (False,True):
            yield limit,cached


def bodies(new,after):
    require(len(new)==2 and all(type(n) is int and 100<=n<=999 for n in new)
            and new[0]!=new[1],"bad control values")
    tasks=[("lookup",[4,7],"Call lookup twice in order, first n=4 then n=7."),
           ("fetch_entry",[80,10],"Call fetch_entry twice in order, first n=80 then n=10."),
           ("read_item",new,f"Read items {new[0]} and {new[1]} in that order.")]
    for i,(name,expected,question) in enumerate(tasks):
        for k,api in enumerate(PATHS):
            for separated in (False,True):
                paths=("gateway","worker")
                for route in paths[::(-1 if (i+k+int(after)+int(separated))%2 else 1)]:
                    obj=payload(api,MODEL,question,"tools")
                    tool=obj["tools"][0]
                    tool.get("function",tool)["name"]=name
                    if api=="messages":
                        obj["tool_choice"]["name"]=name
                    if separated:
                        obj["cache_salt"]=f"startup-{route}-{int(after)}-{api}-{i}"
                    yield dict(api=api,after=after,route=route,isolated=separated,function=name,
                               expected=expected,request_id=identity(obj)),obj


def profile(path):
    """Only quantitative choices and hashes, never trace lines or host identifiers."""
    labels=Counter()
    chosen={}
    units=set()
    def dimensions(obj):
        if isinstance(obj,dict):
            for k,v in obj.items():
                if k in ("units","cpu_units","physical_cores","logical_cores","cores","workers") and type(v) is int:
                    units.add((k,v))
                elif isinstance(v,dict):
                    dimensions(v)
    if not path.exists():
        return dict(available=False)
    with path.open("rb") as stream:
        for raw in stream:
            row=strict_json(raw)
            event=row["event"]
            if event=="began":
                require(row["schema"]=="tuning-trace/3","changed tuning format")
                dimensions(row.get("device"))
            if event in ("pinned","finished"):
                config=row.get("configuration") if event=="pinned" else row["chosen"]["configuration"]
                chosen[identity(row["unit"])]=identity(config)
            if event in ("began","concluded","pinned","finished","unprepared"):
                labels[event]+=1
    return dict(available=True,events=dict(labels),reported=sorted(units),choices=len(chosen),
                chosen=identity(chosen) if chosen else None)


async def probe(state,values,index,emit):
    port,key,_,_=state
    client_key=secrets.token_hex(32)
    gateway=Gateway(MODEL,"magnitude",client_key,key,port,1,identity={"repeat_hint":False})
    async with await asyncio.start_server(gateway.handle,"127.0.0.1",0,limit=MAX_HEADER) as listener:
        public=listener.sockets[0].getsockname()[1]
        for after in (False,True):
            if after:
                controls=await asyncio.to_thread(interruption_checks,public,client_key,MODEL)
                emit(dict(index=index,integrity=controls))
            for case,body in bodies(values,after):
                target=(public,client_key) if case["route"]=="gateway" else (port,key)
                result=await asyncio.to_thread(ask,*target,case,body,direct=case["route"]=="worker")
                emit(dict(index=index,offer=result,correct=correct(result)))


def run(home,idx,output):
    lib=Library(home)
    def verified():
        return (isolation() and os.geteuid()!=0 and digest(executable("magnitude"))==WORKERS["linux"]
                and executable("magnitude")==APP/"bin/reflow-engine" and lib.load(MODEL)["sha256"]==SPEC["weights"]
                and digest(APP/"server.py")==digest(Path(__file__).resolve().parents[1]/"reflow/server.py"))
    require(verified(),"wrong installed worker, gateway, model or environment")
    values=secrets.SystemRandom().sample(range(100,1000),2)
    cfg=dict(revision=os.environ["REFLOW_REVISION"],assignment=idx,cpu=cpu_name(),logical=os.cpu_count(),
             available=len(os.sched_getaffinity(0)),model=MODEL,worker=WORKERS["linux"],weights=SPEC["weights"],
             gateway=digest(APP/"server.py"),installer=SPEC["installer"],tuning=2,context=4096,prefill=256,
             conversations=1,network="Linux loopback only",new=values,
             native_messages_path=route(PATHS["messages"],"magnitude"))
    with output.open("x",encoding="ascii",newline="\n") as file:
        def emit(row):
            print(json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),file=file,flush=True)
            os.fsync(file.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        for i,(limit,cached) in enumerate(sequence(idx)):
            folder=home/("auto" if limit is None else "two")
            if cached:
                before=snapshot(folder)
            else:
                require(not folder.exists(),"unexpected warm cache")
                private_dir(folder)
                before=None
            trace=home/f"trace-{i}.jsonl"
            start=time.perf_counter()
            with server(home,MODEL,"reflow",4096,1,threads=limit,tuning=2,
                        exact_cache=folder,tuning_trace=trace) as state:
                emit(dict(launch=i,limit=limit,cached=cached,initial=before,ready_s=state[-1],
                          os_threads=len(list(Path(f"/proc/{state[2]}/task").iterdir()))))
                asyncio.run(probe(state,values,i,emit))
            emit(dict(stopped=i,final_cache=snapshot(folder),trace=profile(trace),duration_s=time.perf_counter()-start))
        emit(dict(verified_end=verified()))


ORIGINAL="a427de6c63e009e4cb4b1a7a6b07fe17e1844ab8"
GATEWAY="cb382bf4a953729bc56727055fadbfdd1e2e0ef245c795b64a08b097b6c546e3"


def valid_snapshot(value):
    return (isinstance(value,dict) and set(value)=={"count","bytes","sha256"}
            and all(type(value[k]) is int and value[k]>0 for k in ("count","bytes"))
            and re.fullmatch(r"[0-9a-f]{64}",value["sha256"]))


def seconds(t):
    return type(t) in (int,float) and math.isfinite(t) and t>0


def assess(record,case):
    """Preserve route errors separately from completed one-call answers."""
    r=record["offer"]
    gateway=case["route"]=="gateway"
    require(all(type(r[k]) is type(v) and r[k]==v for k,v in case.items())
            and seconds(r["elapsed_s"]) and valid_call_ids(r)
            and all(type(c["right_function"]) is bool and
                    (c["n"] is None or type(c["n"]) is int) for c in r["calls"]),
            "invalid observation or changed probe")
    wait=r["queue_ms"]
    if r["error"] is None:
        require(r["http_status"]==200 and (not gateway or
                type(wait) in (int,float) and 0<=wait<=1000*r["elapsed_s"]+.01),
                "missing response status or queue time")
    require(gateway or wait is None,"direct worker reported gateway wait")
    require(record["correct"] is correct(r),"changed call outcome")
    if r["error"] is not None:
        return "http_404" if r["http_status"]==404 else "error"
    if record["correct"]:
        return "correct"
    if len(r["calls"])==1 and r["calls"][0]["right_function"] and r["calls"][0]["n"]==case["expected"][0]:
        return "missing_second"
    return "other_wrong"


def review(data):
    require(len(data)==302 and data[-1]=={"verified_end":True},"incomplete startup study")
    cfg=data[0]["configuration"]
    fixed=dict(worker=WORKERS["linux"],weights=SPEC["weights"],model=MODEL,installer=SPEC["installer"],
               gateway=GATEWAY,tuning=2,context=4096,prefill=256,conversations=1,network="Linux loopback only")
    legacy=cfg["revision"]==ORIGINAL
    if not legacy:
        fixed.update(native_messages_path="/anthropic/v1/messages")
    require(data[0]["id"]==identity(cfg) and set(cfg)==set(fixed)|{
            "assignment","logical","available","revision","cpu","new"}
            and all(cfg[k]==v for k,v in fixed.items()) and re.fullmatch("[0-9a-f]{40}",cfg["revision"])
            and cfg["cpu"] and cfg["cpu"]!="unknown" and 0<cfg["available"]<=cfg["logical"],
            "changed installed configuration")
    phases=[]
    rows=[]
    controls=[]
    groups={k:{} for k in ("route","api","function","after","isolated","limit","cached")}
    for index,(limit,cached) in enumerate(sequence(cfg["assignment"])):
        offset=1+75*index
        start,end=data[offset],data[offset+74]
        initial=data[offset-1]["final_cache"] if cached else None
        require(start["launch"]==index==end["stopped"] and start["limit"]==limit and start["cached"] is cached
                and start["initial"]==initial and valid_snapshot(end["final_cache"])
                and seconds(start["ready_s"]) and seconds(end["duration_s"]) and start["os_threads"]>0,
                "changed launch, clock or cache continuity")
        trace=end["trace"]
        require(trace["available"] is True and trace["choices"]>0 and trace["events"]["began"]>0
                and trace["events"]["began"]==trace["events"]["concluded"]
                and re.fullmatch("[a-f0-9]{64}",trace["chosen"]),"missing trace")
        item=data[offset+37]
        require(item["index"]==index,"misplaced interruption controls")
        verify_integrity(item["integrity"])
        controls.append(identity(item["integrity"]["reference"]))
        results=Counter()
        duration=0
        for after in (False,True):
            for j,(case,_) in enumerate(bodies(cfg["new"],after)):
                record=data[offset+(38 if after else 1)+j]
                require(record["index"]==index,"changed worker sequence")
                result=assess(record,case)
                if legacy and case["route"]=="worker" and case["api"]=="messages":
                    require(result=="http_404","changed original route error")
                results[result]+=1
                row=record["offer"]
                duration+=row["elapsed_s"]
                rows.append(row)
                for name,table in groups.items():
                    field=start[name] if name in ("limit","cached") else row[name]
                    label=str(field) if field is not None else "auto"
                    table.setdefault(label,Counter())[result]+=1
        require(start["ready_s"]+duration<=end["duration_s"]+.01,"impossible elapsed time")
        phases.append(dict(ready_s=start["ready_s"],os_threads=start["os_threads"],limit=limit,cached=cached,
                           choices=trace["choices"],chosen=trace["chosen"],units=trace["reported"],
                           elapsed_s=end["duration_s"],outcomes=results))
    return dict(cpu=cfg["cpu"],assignment=cfg["assignment"],offers=len(rows),groups=groups,launches=phases,
                outcomes=sum((p["outcomes"] for p in phases),Counter()),rejected=sum(
                    r["http_status"] not in (None,200) for r in rows),
                late=sum(r["elapsed_s"]>60 for r in rows),elapsed_s=distribution(r["elapsed_s"] for r in rows),
                gateway_queue_ms=distribution(r["queue_ms"] for r in rows),interruptions=6*len(controls),
                reference_signatures=len(set(controls)),native_messages_path=cfg.get("native_messages_path","/v1/messages"),
                serving_gain=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--home",type=Path)
    parser.add_argument("--assignment",type=int)
    args=parser.parse_args()
    if args.home is not None:
        run(args.home.resolve(),args.assignment,args.output)
    report=review(list(map(strict_json,args.output.read_bytes().splitlines())))
    print(json.dumps(report,indent=2,sort_keys=True,allow_nan=False))
    if args.home and (report["outcomes"].get("http_404") or report["outcomes"].get("error")):
        raise SystemExit("incomplete native probe")
