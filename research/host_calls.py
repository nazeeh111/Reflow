"""CPU-stratified Linux application check, with a separate corrected native probe."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from functools import lru_cache
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
import random
import secrets
import time

from reflow.client import status_at, strict_json
from reflow.engine import executable
from reflow.guidance import repeat_turn
from reflow.models import CATALOG, digest, Library, private_dir
from reflow.protocols import PATHS, require
from reflow.server import Gateway, MAX_HEADER, route
from tools.installed import interruption_checks
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from tools.release import verify_integrity
from . import linux_calls as linux, linux_startup as startup
from . import platform_calls as first, repeat_calls as repeat
from .measure import identity

MODEL=linux.SPEC["model"]
TARGET="AMD EPYC 9V45 96-Core Processor"
HOSTS=range(1,7)
SPEC=dict(linux.SPEC,study="linux-hosts",gateway=startup.GATEWAY,
          native_messages_path="/anthropic/v1/messages",tuning=2,network="Linux loopback only",
          hosts=len(HOSTS),target_cpu=TARGET)


@lru_cache(maxsize=1)
def exclusions():
    used=set(linux.exclusions())
    for panel in "ab":
        for case,_ in linux.jobs(6351647935512149761,panel):
            used.add((case["function"],tuple(case["expected"])))
    require(len(used)==401,"changed prior prompts")
    return frozenset(used)


def jobs(seed,panel):
    """Draw 72 disjoint rounds. Give each host twelve rounds without replacement."""
    require(type(seed) is int and 0<=seed<2**63 and type(panel) is int and panel in HOSTS,
            "unexpected panel")
    rng=random.Random(seed)
    rounds=repeat.ROUNDS
    count=len(HOSTS)*rounds
    used=set(exclusions())
    def draw(name,values):
        return rng.sample([t for t in values if (name,t) not in used],count)
    short=draw("read_item",permutations(range(1,10),2))
    long=draw("fetch_entry",permutations(range(10,100),2))
    single=draw("read_value",((n,) for n in range(10,100)))
    triples=[]
    while len(triples)<count:
        t=tuple(rng.sample(range(10,100),3))
        if ("lookup",t) not in used:
            triples.append(t)
            used.add(("lookup",t))
    for i in range(rounds):
        index=i*len(HOSTS)+panel-1
        a,b=short[index]
        x,y=long[index]
        one,=single[index]
        j,k,m=triples[index]
        tasks=[("read_item",[a,b],f"Call read_item twice in order, first n={a} then n={b}."),
               ("fetch_entry",[x,y],f"Call fetch_entry twice in order, first n={x} then n={y}."),
               ("read_value",[one],f"Call read_value once with n={one}."),
               ("lookup",[j,k,m],f"Call lookup three times in order, first n={j}, then n={k}, then n={m}.")]
        yield from first.paired_jobs(tasks,panel,i,rng,rounds,repeat.POLICIES)
    yield from repeat.transfer(random.Random(seed^(1<<63)^panel),panel,200+45*(panel-1))


def guards(seed,panel,after):
    """Prior misses may veto the instruction. They never count toward its effect."""
    rng=random.Random(seed^(1<<64)^panel)
    values=rng.sample(range(100,1000),2)
    for i,(case,body) in enumerate(startup.bodies(values,after)):
        for enabled in (False,True)[::(-1 if (i//2+panel+int(after))%2 else 1)]:
            original=body
            if enabled and case["isolated"]:
                original=dict(body,cache_salt=body["cache_salt"]+"-hint")
            request=repeat_turn(PATHS[case["api"]],original) if enabled else original
            require(request is not None and len(json.dumps(original).encode())<=1024,"outside hint scope")
            yield dict(case,hint=enabled,request_id=identity(request)),request


async def probe(state,seed,panel,emit):
    port,key,_,ready=state
    client=secrets.token_hex(32)
    gateway=Gateway(MODEL,"magnitude",client,key,port,1,identity={"repeat_hint":False})
    async with await asyncio.start_server(gateway.handle,"127.0.0.1",0,limit=MAX_HEADER) as listener:
        public=listener.sockets[0].getsockname()[1]
        emit(dict(probe=ready))
        for after in (False,True):
            if after:
                check=await asyncio.to_thread(interruption_checks,public,client,MODEL)
                emit(dict(probe_interruptions=check))
            for case,body in guards(seed,panel,after):
                direct=case["route"]=="worker"
                address=(port,key) if direct else (public,client)
                r=await asyncio.to_thread(first.ask,*address,case,body,direct=direct)
                emit(dict(guard=r,correct=first.correct(r)))


class Panel(first.Run):
    def __init__(self,file,seed,panel):
        self.file=file
        self.cfg=dict(SPEC,worker=linux.WORKERS["linux"],device="cpu",panel=panel,
                      hardware=cpu_name(),cpus=os.cpu_count(),available=len(os.sched_getaffinity(0)),
                      run=int(os.environ["REFLOW_RUN"]),attempt=int(os.environ["REFLOW_ATTEMPT"]),
                      revision=os.environ["REFLOW_REVISION"],exclusions=identity(sorted(exclusions())))
        self.emit(dict(configuration=self.cfg,id=identity(self.cfg)))
        self.emit(dict(seed=seed))
        self.jobs=list(jobs(seed,panel))


def run(path,home,seed,panel):
    def verified():
        worker=executable("magnitude")
        return (isolation() and os.geteuid()!=0 and worker==startup.APP/"bin/reflow-engine"
                and digest(worker)==linux.WORKERS["linux"] and Library(home).load(MODEL)["sha256"]==SPEC["weights"]
                and digest(startup.APP/"server.py")==digest(Path(__file__).resolve().parents[1]/"reflow/server.py")
                ==SPEC["gateway"] and route(PATHS["messages"],"magnitude")==SPEC["native_messages_path"])
    require(verified() and not (home/"kernels").exists(),"wrong profile, worker, gateway or network")
    with path.open("x",encoding="ascii",newline="\n") as file:
        recorder=Panel(file,seed,panel)
        t=time.perf_counter()
        with server(home,MODEL,"product",4096,1,tuning=2,bin_dir=startup.APP/"bin") as (port,key,_,_):
            state=status_at(port,key)
            require(state["repeat_hint"] is False and state["threads"] is None,"not the untreated worker")
            recorder.measure(port,key,state,"before")
            controls=interruption_checks(port,key,MODEL)
            recorder.emit(dict(interruptions=controls))
            recorder.measure(port,key,state,"after")
        recorder.emit(dict(panel_s=time.perf_counter()-t))
        t=time.perf_counter()
        with server(home,MODEL,"reflow",4096,1,tuning=2,exact_cache=private_dir(home/"direct")) as state:
            asyncio.run(probe(state,seed,panel,recorder.emit))
        recorder.emit(dict(probe_s=time.perf_counter()-t,verified_end=verified()))

def grade(data):
    """Reconstruct all six route combinations before assigning any primary credit."""
    require(len(data)==480 and data[-1]["verified_end"] is True,"incomplete host ledger")
    cfg=data[0]["configuration"]
    seed=data[1]["seed"]
    panel=cfg["panel"]
    require(cfg["hardware"] and cfg["hardware"]!="unknown" and cfg["available"]==4 and cfg["cpus"]==4
            and cfg["attempt"]==1 and type(cfg["run"]) is int and cfg["run"]>0,
            "unknown CPU profile")
    for check in (data[154]["interruptions"],data[406]["probe_interruptions"]):
        verify_integrity(check)
    main=data[:154]+data[155:332]
    result=repeat.grade(main,spec=SPEC,generate=jobs,exclude=exclusions,workers=linux.WORKERS)
    duration=data[332]["panel_s"]
    require(startup.seconds(duration) and duration>=result["ready_s"]+sum(x["offer"]["elapsed_s"]
            for x in main if "offer" in x),"impossible panel duration")
    probe_s=data[-1]["probe_s"]
    ready=data[333]["probe"]
    require(startup.seconds(probe_s) and startup.seconds(ready),"unknown probe cost")
    outcomes={"original":Counter(),"repeat":Counter()}
    counts={}
    late=0
    route_errors=0
    elapsed=0
    signatures={}
    changed=[]
    for after in (False,True):
        for j, (case,_) in enumerate(guards(seed,panel,after)):
            entry=data[(407 if after else 334)+j]
            r=entry["guard"]
            status=startup.assess(dict(offer=r,correct=entry["correct"]),case)
            elapsed+=r["elapsed_s"]
            late+=int(r["elapsed_s"]>SPEC["budget_s"])
            route_errors+=int(r["error"] is not None)
            arm="repeat" if case["hint"] else "original"
            outcomes[arm][status]+=1
            signature=[(t["n"],t["right_function"]) for t in r["calls"]]
            pair=signatures.setdefault((after,j//2),{})
            pair[arm]=signature
            if len(pair)==2 and pair["repeat"]!=[(n,True) for n in case["expected"]]:
                if pair["repeat"]!=pair["original"] or pair["repeat"]!=[(n,True) for n in case["expected"][:1]]:
                    changed.append([after,j//2])
            label=".".join((arm,case["route"],case["api"],case["function"]))
            counts.setdefault(label,Counter())[status]+=1
    require(ready+elapsed<=probe_s+.01,"impossible probe duration")
    same=data[154]["interruptions"]["reference"]==data[406]["probe_interruptions"]["reference"]
    target=cfg["hardware"]==TARGET
    groups=[result["groups"][name] for name in ("all","transfer")]
    complete=all(not s["late"] and not s["incomplete"] and not s["rejected"]
                 for g in groups for s in g["arms"].values())
    safe=bool(result["eligible"] and complete and not result["invalid_rounds"]
              and not result["changed_or_invalid_failures"]
              and all(not g["lost"] and not g["lost_credit"] for g in groups)
              and same and not late and not route_errors and not changed)
    gates=safe and outcomes["repeat"]["correct"]==72
    result.update(panel=panel,cpu=cfg["hardware"],target=target,safe=safe,changed_guards=changed,
                  qualified=bool(target and result["panel_pass"] and gates),panel_s=duration,probe_s=probe_s,
                  probe_ready_s=ready,probe_outcomes=outcomes,probe_counts=counts,
                  probe_errors=route_errors,probe_late=late,probe_pass=gates,matched_reference=same)
    return result


def record_digest(data):
    # The public runner writes one compact sorted JSON record and LF per line.
    return hashlib.sha256(b"".join((json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False)
                                    +"\n").encode("ascii") for row in data)).hexdigest()


def check_install(lines,passed,worker):
    """Reconstruct the original DEB check, including the last partial round."""
    portable="8b51ab300d8da265f9bf6c19f388330a7d965873b411f01bef21f07890e2139a"
    # This fixed build emitted these reference and boundary fields in that order.
    ref=dict(sha256="e2f6e357672e20a2feebe5311e37026e88fb7cfecf573a614c938651f323fd84",
             completion_tokens=10,prompt_tokens=221)
    points=[("prefill",dict(prefill=256,prompt=2017)),("decode",dict(visible_chunks=2))]
    expected=[f"Installed interruption {i} {phase} {point} {ref}"
              for i in range(3) for phase,point in points]
    events=iter(x for x in lines if x.startswith(("Installed plan ","Mixed suite ",
                "Installed outcomes ","Installed interruption ","Installed pass ")))
    def take(message):
        require(next(events,None)==message,"changed installed check")
    for model,needs,binary in [("qwen3-06b",1730519040,portable),(MODEL,2888810240,worker),
                               (MODEL,1807585536,portable)]:
        take(f"Installed plan linux {model} {needs} "+CATALOG[model]["sha256"])
        if binary==worker:
            for line in expected:
                take(line)
        for index in range(1,4):
            take(f"Mixed suite linux {model} {index}")
            missed=binary==worker and not passed
            probes=[f"Installed pass {model} {api} {check}" for api in PATHS
                    for check in ("text","schema","cancel","tools") if not (missed and check=="tools")]
            require(Counter(next(events,None) for _ in probes)==Counter(probes),"changed installed passes")
            errors=[(api,"tools","ValueError","second lookup missing")
                    for api in ("messages","responses","chat")] if missed else []
            take(f"Installed outcomes linux {model} {binary} {errors}")
            if missed:
                break
        if binary==worker and not passed:
            break
    require(next(events,None) is None,"extra installed outcomes")


def verify_jobs(sets,manifest,receipts=None):
    """Bind eligibility to the original six assignments, including installation failures."""
    run,revision=manifest["run"],manifest["revision"]
    if receipts is None:
        receipts=strict_json((repeat.ROOT/"runs.json").read_bytes())
    jobs=manifest["jobs"]
    require(len(jobs)==len(HOSTS) and {j["assignment"] for j in jobs}==set(HOSTS)
            and manifest["attempt"]==1 and type(run) is int and run>0
            and manifest["installer"]==SPEC["installer"],"unmatched installer run")
    ids=[manifest["draw"],*(job["id"] for job in jobs)]
    require(len(set(ids))==len(ids) and all(type(i) is int and i>0 for i in ids),"missing distinct job IDs")
    require(len({d[2]["session_hash"] for d in sets})==len(HOSTS),"reused service session")
    for data in sets:
        cfg=data[0]["configuration"]
        [job]=[j for j in jobs if j["assignment"]==cfg["panel"]]
        receipt=receipts.get("serving/host-calls-"+"abcdef"[cfg["panel"]-1]+".jsonl")
        require(receipt==dict(job=job["id"],run=run,revision=revision,artifact="host-calls.jsonl",
                             records=len(data),outcome=job["conclusion"],sha256=job["ledger_sha256"]),
                "unmatched original job receipt")
        require(job["run"]==run==cfg["run"] and job["revision"]==revision==cfg["revision"]
                and job["ledger_sha256"]==record_digest(data) and manifest["seed"]==str(data[1]["seed"]),
                "unmatched run, draw, ledger or revision")
        prior=job["conclusion"]
        lines=job["observations"]
        require(prior in ("failure","success") and job["stages"]==[prior,"success"]
                and "Installed hint linux "+cfg["worker"]+" False" in lines
                and job["installer_checked"] is True,"unverified installer, profile or diagnostics")
        [cpu]=[strict_json(x[14:].encode()) for x in lines if x.startswith("Installed CPU ")]
        require(job["assigned"]==dict(cpu=[cfg["hardware"]],cpus=cfg["cpus"],available=cfg["available"])
                and cpu==job["cpu"] and cpu["cpu"]==cfg["hardware"] and cpu["worker"]==cfg["worker"]
                and cpu["available"]==cfg["available"] and cpu["tuning_seconds"]==2 and cpu["threads"] is None,
                "installed worker or hardware mismatch")
        check_install(lines,prior=="success",cfg["worker"])
        if prior=="success":
            require("Verified Reflow-0.1.0-native-linux-amd64.deb "+SPEC["installer"] in lines,
                    "original installation check incomplete")
        else:
            require("RuntimeError: installed interoperability failure" in lines,
                    "failure outside original interoperability check")


def compare(sets,manifest,*,receipts=None):
    require(len(sets)==len(HOSTS) and {d[0]["configuration"]["panel"] for d in sets}==set(HOSTS),
            "missing or duplicate assignment")
    verify_jobs(sets,manifest,receipts)
    reports=list(map(grade,sets))
    target=[r for r in reports if r["target"]]
    inputs={(r["offer"]["function"],tuple(r["offer"]["expected"])) for d in sets for r in d if "offer" in r}
    require(len(inputs)==len(HOSTS)*52 and not inputs.intersection(exclusions()),"repeated question tuple")
    safe=all(r["safe"] for r in reports)
    return dict(hosts=len(reports),target_hosts=len(target),distinct_tasks=len(inputs),
                eligible_target=bool(safe and len(target)>=2 and all(r["qualified"] for r in target)),
                general_linux=False,serving_gain=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--home",type=Path)
    p.add_argument("--manifest",type=Path)
    p.add_argument("--panel",type=int)
    p.add_argument("--seed",type=int)
    args=p.parse_args()
    if args.home:
        require(len(args.ledger)==1,"one output per host")
        run(args.ledger[0],args.home.resolve(),args.seed,args.panel)
    sets=[list(map(strict_json,path.read_bytes().splitlines())) for path in args.ledger]
    if len(sets)>1 and not args.manifest:
        p.error("a six-host comparison needs the original job manifest")
    result=grade(sets[0]) if len(sets)==1 else compare(sets,strict_json(args.manifest.read_bytes()))
    print(json.dumps(result,indent=2,sort_keys=True,allow_nan=False))
    if args.home and result["probe_errors"]:
        raise SystemExit("transport failure in corrected probe")
