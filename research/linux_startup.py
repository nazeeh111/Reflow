"""Same-host startup diagnostics after an independent untouched Linux installer test."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
import secrets
import time

from reflow.client import strict_json
from reflow.engine import executable
from reflow.models import Library, private_dir, digest
from reflow.protocols import PATHS, payload, require
from reflow.server import Gateway, MAX_HEADER
from tools.installed import interruption_checks
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .frozen import snapshot
from .linux_calls import WORKERS, SPEC
from .measure import identity
from .platform_calls import ask, correct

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
                result=await asyncio.to_thread(ask,*target,case,body)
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
             conversations=1,network="Linux loopback only",new=values)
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


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--home",type=Path,required=True)
    parser.add_argument("--assignment",type=int,required=True)
    args=parser.parse_args()
    run(args.home.resolve(),args.assignment,args.output)
