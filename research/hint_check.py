"""Compare one frozen instruction with both prior Linux conditions on fresh tasks."""
from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import time

from reflow.client import status_at, strict_json
from reflow.models import Library, digest
from reflow.protocols import PATHS, require
from tools.installed import interruption_checks
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from tools.release import verify_integrity
from . import hint_pilot as pilot, platform_calls as first, repeat_calls as repeat
from .measure import Pulse, identity, distribution, paired_interval
from .slots import WORKER, sample

ARMS=("base","repeat","separate")
ORDER=list(itertools.permutations(ARMS))
STAGES=("start",*range(12),"transfer","end")
SPEC=dict(study="hint-check",worker=pilot.SPEC["worker"],weights=pilot.SPEC["weights"],
          model=pilot.MODEL,context=4096,slots=1,prefill=256,tuning=2,deadline_s=60,
          network="Linux loopback only",device="cpu",offers=522,rounds=12,max_rss=3<<30,
          max_gap=.25,max_wake_ms=50,hints={k:pilot.HINTS[k] for k in ARMS})


GUIDANCE=dict(SPEC,study="guidance",offers=540)


@lru_cache(maxsize=2)
def excluded(extension=False):
    used=set(pilot.host_calls.exclusions())
    receipts=strict_json((repeat.ROOT/"runs.json").read_bytes())
    for letter in "abcdef":
        name="serving/host-calls-"+letter+".jsonl"
        data=(repeat.ROOT/name).read_bytes()
        require(hashlib.sha256(data).hexdigest()==receipts[name]["sha256"],"previous inputs changed")
        for line in data.splitlines():
            task=strict_json(line).get("offer")
            if task:
                used.add((task["function"],tuple(task["expected"])))
    require(len(used)==713,"missing prior question")
    for task,_ in pilot.development():
        used.add((task["function"],tuple(task["expected"])))
    if extension:
        for letter in "ab":
            name="serving/hint-check-"+letter+".jsonl"
            data=(repeat.ROOT/name).read_bytes()
            require(hashlib.sha256(data).hexdigest()==receipts[name]["sha256"],"earlier job changed")
            for line in data.splitlines():
                task=strict_json(line).get("offer")
                if task:
                    used.add((task["function"],tuple(task["expected"])))
        require(len(used)==817,"missing earlier instruction example")
    return frozenset(used)


def questions(seed,panel):
    """The first argument comes from a disjoint set for each job."""
    require(type(seed) is int and 0<=seed<2**63 and panel in ("a","b"),"invalid panel or draw")
    rng=random.Random(seed)
    digits=range(1,5) if panel=="a" else range(5,10)
    left=range(10,55) if panel=="a" else range(55,100)
    def pick(name,domain,amount):
        return rng.sample([t for t in domain if (name,t) not in excluded()],amount)
    short=pick("load_item",((a,b) for a in digits for b in range(1,10) if a!=b),12)
    singles=pick("read_number_by_id",((a,) for a in left),12)
    long={name:pick(name,((a,b) for a in left for b in range(10,100) if a!=b),6)
          for name in ("read_item","fetch_entry")}
    triples=[]
    for a in rng.sample(list(left),12):
        while True:
            j,k=rng.sample([n for n in range(10,100) if n!=a],2)
            if ("lookup",(a,j,k)) not in excluded():
                triples.append((a,j,k))
                break
    for i in range(12):
        a,b=short[i]
        name=("read_item","fetch_entry")[i%2]
        x,y=long[name][i//2]
        v,=singles[i]
        n,m,k=triples[i]
        tasks=[("load_item",[a,b],f"Call load_item twice in order, first n={a} then n={b}."),
               (name,[x,y],f"Call {name} twice in order, first n={x} then n={y}."),
               ("read_number_by_id",[v],f"Call read_number_by_id once with n={v}."),
               ("lookup",[n,m,k],f"Call lookup three times in order, first n={n}, then n={m}, then n={k}.")]
        pairs=first.paired_jobs(tasks,panel,i,rng,12,repeat.POLICIES)
        yield i,[(r,b) for r,b in pairs if r["variant"]=="isolated"]
    transfer=repeat.transfer(rng,panel,500 if panel=="a" else 600)
    yield "transfer",[(r,b) for r,b in transfer if r["variant"]=="isolated"]


def edge_questions(seed,panel):
    """Cover every remaining one-digit pair, with two extra probes per panel."""
    require(type(seed) is int and 0<=seed<2**63 and panel in ("a","b"),"invalid panel or draw")
    rng=random.Random(seed)
    digits=range(1,5) if panel=="a" else range(5,9)
    short=[pair for d in digits for pair in ((0,d),(d,0),(d,d))]
    rng.shuffle(short)
    small=rng.choices(digits,k=12)
    medium=rng.sample(range(10,100),12)
    large=rng.sample(range(100,200) if panel=="a" else range(200,300),48)
    def item(a,b):
        return "read_item",[a,b],f"Call read_item twice in order, first n={a} then n={b}."
    def cases(tasks,i):
        pairs=first.paired_jobs(tasks,panel,i,rng,12,repeat.POLICIES)
        return [(r,b) for r,b in pairs if r["variant"]=="isolated"]
    for i in range(12):
        x,y=small[i],medium[i]
        if i%2:
            x,y=y,x
        v,n,m,k=large[4*i:4*i+4]
        tasks=[item(*short[i]),
               ("fetch_entry",[x,y],f"Call fetch_entry twice in order, first n={x} then n={y}."),
               ("read_number_by_id",[v],f"Call read_number_by_id once with n={v}."),
               ("lookup",[n,m,k],f"Call lookup three times in order, first n={n}, then n={m}, then n={k}.")]
        yield i,cases(tasks,i)
    transfer=repeat.transfer(rng,panel,700 if panel=="a" else 800)
    yield "transfer",[(r,b) for r,b in transfer if r["variant"]=="isolated"]
    d=0 if panel=="a" else 9
    yield "extra",cases([item(d,d),item(d,9-d)],12)


def schedules(rng):
    """Rotate each API and task slot through all six orders per half."""
    matrix=[{} for _ in range(12)]
    for second in (False,True):
        for group in (("load_item","two_digit"),("read_number_by_id","lookup")):
            slots=list(itertools.product(PATHS,group))
            rng.shuffle(slots)
            symbols=rng.sample(ORDER,6)
            # Keep the same row shifts across both halves for balanced
            # even and odd two-digit names, with parity swapped at midpoint.
            if second and group[0]=="load_item":
                for i in range(6):
                    for key in slots:
                        matrix[i+6][key]=matrix[i^1][key]
            else:
                shifts=rng.sample(range(6),6)
                for i,shift in enumerate(shifts):
                    for j,key in enumerate(slots):
                        matrix[i+int(second)*6][key]=symbols[(shift+j)%6]
    return matrix


def blocks(seed,panel,extension=False):
    guards=[(r,b) for r,b in pilot.development() if (r["function"],r["expected"]) in (
            ("lookup",[4,7]),("fetch_entry",[80,10]),("read_item",[2,5]))]
    require(len(guards)==9,"missing regressions")
    rng=random.Random(seed^(1<<63))
    matrix=schedules(rng)
    draw=edge_questions if extension else questions
    for stage,examples in [("start",guards),*draw(seed,panel),("end",guards)]:
        # Balance all six orders within each scored round.
        if type(stage) is int:
            def slot(name):
                if extension and name=="read_item":
                    return "load_item"
                return "two_digit" if name in ("read_item","fetch_entry") else name
            orders=[matrix[stage][r["api"],slot(r["function"])] for r,_ in examples]
        else:
            orders=ORDER*(1 if stage=="extra" else 2)
            rng.shuffle(orders)
        entries=[]
        for pair,(r,body) in enumerate(examples):
            for variant in orders[pair]:
                item=dict(body)
                if "cache_salt" in body:
                    item["cache_salt"]=f"check-{panel}-{stage}-{pair}-{variant}"
                request=pilot.instruction(r["api"],item,SPEC["hints"][variant])
                descriptor=dict(stage=stage,pair=pair,variant=variant,api=r["api"],function=r["function"],
                                parameter=r.get("parameter","n"),expected=r["expected"],request_id=identity(request))
                entries.append((descriptor,request))
        yield stage,entries


def run(home,path,panel,extension=False):
    spec=GUIDANCE if extension else SPEC
    def verified():
        return (isolation() and os.geteuid()!=0 and digest(WORKER)==SPEC["worker"]
                and Library(home).load(pilot.MODEL)["sha256"]==SPEC["weights"])
    require(verified(),"unverified comparison")
    cfg=dict(spec,revision=os.environ["REFLOW_REVISION"],cpu=cpu_name(),logical=os.cpu_count(),
             available=len(os.sched_getaffinity(0)),panel=panel,exclusions=identity(sorted(excluded(extension))),
             run=int(os.environ["REFLOW_RUN"]),attempt=int(os.environ["REFLOW_ATTEMPT"]))
    require(cfg["attempt"]==1 and cfg["run"]>0,"first dispatch required")
    with path.open("x",encoding="ascii",newline="\n") as out:
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=out,flush=True)
            os.fsync(out.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        entered=time.perf_counter()
        with server(home,pilot.MODEL,"product",4096,1,tuning=2) as (port,key,pid,ready):
            state=status_at(port,key)
            require(state["worker_sha256"]==cfg["worker"] and state["sha256"]==cfg["weights"]
                    and state["device"]=="cpu" and state["engine"]=="magnitude" and state["threads"] is None
                    and state["repeat_hint"] is False and state["tuning_seconds"]==2 and
                    [state["workload"][k] for k in ("context","concurrency","prefill")]==[4096,1,256],
                    "changed application or workload")
            seed=secrets.randbits(63)
            emit(dict(seed=seed,ready_s=ready,session_hash=identity(state["session"])))
            for stage,items in blocks(seed,panel,extension):
                if stage==6:
                    t=time.perf_counter()
                    control=interruption_checks(port,key,pilot.MODEL)
                    emit(dict(integrity=control,seconds=time.perf_counter()-t))
                begin=time.perf_counter()
                with Pulse() as clock, sample(pid) as tree:
                    elapsed=serial(port,key,items,emit)
                observed_s=time.perf_counter()-begin
                end=status_at(port,key)
                emit(dict(window=stage,elapsed_s=elapsed,observed_s=observed_s,
                          host=distribution(clock.delay),sum_ms=math.fsum(clock.delay),
                          peak_rss=max((v for _,v in tree.values),default=0),**tree.coverage(),
                          stable=end["session"]==state["session"] and end["worker_sha256"]==cfg["worker"]))
        emit(dict(verified_end=verified(),elapsed_s=time.perf_counter()-entered))


def serial(port,key,items,emit):
    """Charge dispatch and prior ledger writes to the newly arrived request."""
    start=time.perf_counter()
    completed=0.
    for case,body in items:
        arrived=completed
        dispatch=time.perf_counter()-start
        row=first.ask(port,key,case,body)
        completed=time.perf_counter()-start
        emit(dict(offer=dict(row,service_s=row["elapsed_s"],elapsed_s=completed-arrived,
                             arrival_s=arrived,dispatch_s=dispatch,completion_s=completed)))
    return completed


def timer_fits(reading):
    elapsed=reading["elapsed_s"]
    observed=reading["observed_s"]
    h=reading["host"]
    if not pilot.monitored(reading,elapsed):
        return False
    n=h["n"]
    total=reading["sum_ms"]
    if not (type(total) in (int,float) and math.isfinite(total) and total>=0):
        return False
    # Each reported rank must attain its value. Intermediate samples
    # lie between the two ranks on either side.
    high=low=h["min"]
    rank=1
    value=h["min"]
    for q,label in ((.50,"p50"),(.95,"p95"),(.99,"p99"),(1,"max")):
        end=math.ceil(n*q)
        if end>rank:
            low+=(end-rank-1)*value+h[label]
            high+=(end-rank)*h[label]
        rank,value=end,h[label]
    span=n*.05+total/1000
    return (low-1e-6<=total<=high+1e-6 and span<=observed+.000001
            and span+.05+h["max"]/1000>=elapsed)


def positive(t):
    return type(t) in (int,float) and math.isfinite(t) and t>0


def grade(data):
    extension=data[0]["configuration"]["study"]==GUIDANCE["study"]
    spec=GUIDANCE if extension else SPEC
    require(len(data)==(560 if extension else 541) and data[-1]["verified_end"] is True,"incomplete instruction study")
    cfg=data[0]["configuration"]
    require(set(cfg)==set(SPEC)|{"revision","cpu","logical","available","panel","exclusions","run","attempt"}
            and identity(cfg)==data[0]["id"] and identity({k:cfg[k] for k in spec})==identity(spec)
            and type(cfg["run"]) is int and cfg["run"]>0 and type(cfg["attempt"]) is int and cfg["attempt"]==1
            and re.fullmatch("[0-9a-f]{40}",cfg["revision"]) and cfg["logical"]==cfg["available"]==4
            and cfg["exclusions"]==identity(sorted(excluded(extension))) and cfg["cpu"] and cfg["cpu"]!="unknown"
            and re.fullmatch("[0-9a-f]{64}",data[1]["session_hash"]) and positive(data[1]["ready_s"]),
            "unmatched comparison")
    stream=iter(data[2:-1])
    responses={arm:[] for arm in ARMS}
    monitors=[]
    refs=set()
    times=[]
    for stage,items in blocks(data[1]["seed"],cfg["panel"],extension):
        if stage==6:
            control=next(stream)
            verify_integrity(control["integrity"])
            require(positive(control["seconds"]),"invalid interruption duration")
            integrity_s=control["seconds"]
            reference=control["integrity"]["reference"]
        current=[]
        previous=0.
        for case,_ in items:
            r=next(stream)["offer"]
            pilot.check_offer(r,case)
            require(all(type(r[k]) in (int,float) and math.isfinite(r[k]) for k in
                        ("arrival_s","dispatch_s","completion_s","service_s"))
                    and r["arrival_s"]==previous<=r["dispatch_s"] and positive(r["service_s"])
                    and r["dispatch_s"]+r["service_s"]<=r["completion_s"]+1e-6
                    and abs(r["completion_s"]-previous-r["elapsed_s"])<1e-6
                    and (r["queue_ms"] is None or type(r["queue_ms"]) in (int,float)
                         and 0<=r["queue_ms"]<=1000*r["service_s"]+.01),"invalid arrival or service clock")
            previous=r["completion_s"]
            current.append(r)
            if stage not in ("start","end"):
                refs.add((r["function"],tuple(r["expected"])))
        reading=next(stream)
        elapsed=reading["elapsed_s"]
        require(type(reading["window"]) is type(stage) and reading["window"]==stage
                and positive(elapsed) and positive(reading["observed_s"])
                and reading["observed_s"]>=elapsed==previous,
                "impossible observation window")
        eligible=reading["stable"] is True and timer_fits(reading)
        monitors.append(dict(stage=stage,eligible=eligible,rss=reading["peak_rss"],wake=reading["host"]["p99"]))
        times.append(reading["observed_s"])
        for r in current:
            right=first.correct(r)
            responses[r["variant"]].append(dict(r,right=right,credit=bool(right and eligible
                                                       and r["elapsed_s"]<=SPEC["deadline_s"])))
    wall=data[-1]["elapsed_s"]
    require(not list(stream) and positive(wall) and wall>=sum(times)+integrity_s+data[1]["ready_s"]
            and len(refs)==(54 if extension else 52) and not refs.intersection(excluded(extension)),"changed draw or impossible duration")
    def stats(rows):
        return dict(offers=len(rows),correct=sum(r["right"] for r in rows),credits=sum(r["credit"] for r in rows),
                    late=sum(r["elapsed_s"]>SPEC["deadline_s"] for r in rows),
                    rejected=sum(r["http_status"] not in (None,200) for r in rows),
                    incomplete=sum(r["error"] is not None for r in rows),
                    invalid_ids=sum(not first.valid_call_ids(r) for r in rows),
                    time_s=distribution(r["elapsed_s"] for r in rows),
                    service_s=distribution(r["service_s"] for r in rows),
                    dispatch_s=distribution(r["dispatch_s"]-r["arrival_s"] for r in rows),
                    queue_ms=distribution(r["queue_ms"] for r in rows),
                    correct_by_api={api:sum(r["right"] and r["api"]==api for r in rows) for api in PATHS},
                    omissions=sum(not r["right"] and len(r["calls"])<len(r["expected"])
                                  and all(c["right_function"] and c["n"]==n
                                          for c,n in zip(r["calls"],r["expected"])) for r in rows),
                    wrong_functions=dict(Counter(r["function"] for r in rows if not r["right"])))
    groups={"all":lambda r:True,"guards":lambda r:r["stage"] in ("start","end"),
            "transfer":lambda r:r["stage"]=="transfer","main":lambda r:type(r["stage"]) is int,
            "double":lambda r:type(r["stage"]) is int and len(r["expected"])==2}
    if extension:
        groups.update(extra=lambda r:r["stage"]=="extra",
                      digit_pairs=lambda r:r["function"]=="read_item" and type(r["stage"]) is int,
                      repeated=lambda r:r["function"]=="read_item" and len(set(r["expected"]))==1,
                      zero=lambda r:r["function"]=="read_item" and 0 in r["expected"])
    scores={k:{a:stats([r for r in group if filt(r)]) for a,group in responses.items()}
            for k,filt in groups.items()}
    require(all(v["offers"]==spec["offers"]//3 for v in scores["all"].values()),"unmatched arms")
    comparisons={}
    for arm in ARMS[:2]:
        lost=lost_credit=changed=unsafe=0
        delta=[0]*12
        raw=[0]*12
        for a,b in zip(responses[arm],responses["separate"],strict=True):
            require(all(a[k]==b[k] for k in ("stage","pair","api","function","parameter","expected")),
                    "not paired")
            lost+=int(a["right"] and not b["right"])
            lost_credit+=int(a["credit"] and not b["credit"])
            def calls(r):
                return [(c["right_function"],c["n"]) for c in r["calls"]]
            if not b["right"]:
                changed+=int(calls(a)!=calls(b))
                unsafe+=int(not b["calls"] or calls(b)!=[(True,n) for n in b["expected"][:len(b["calls"])]])
            if groups["double"](a):
                raw[a["stage"]]+=int(b["right"])-int(a["right"])
                delta[a["stage"]]+=int(b["credit"])-int(a["credit"])
        comparisons[arm]=dict(lost=lost,lost_credit=lost_credit,changed_errors=changed,unsafe_errors=unsafe,
            delta=delta,correct_delta=raw,paired_95=paired_interval(delta),
            credit_97_5=repeat.exact_interval(delta),correct_97_5=repeat.exact_interval(raw))
    valid=all(r["eligible"] for r in monitors) and all(not any(v[k] for k in (
        "late","incomplete","rejected","invalid_ids")) for v in scores["all"].values())
    passed=(valid and all(not(c["lost"] or c["lost_credit"] or c["changed_errors"] or c["unsafe_errors"])
            and min(c[k][0] for k in ("paired_95","credit_97_5","correct_97_5"))>0
            for c in comparisons.values()) and scores["guards"]["separate"]["credits"]==18
            and (not extension or (scores["digit_pairs"]["separate"]["credits"]==36
                                   and scores["extra"]["separate"]["credits"]==6)))
    return dict(cpu=cfg["cpu"],panel=cfg["panel"],valid=valid,passed=passed,offers=spec["offers"],
                scores=scores,comparisons=comparisons,reference=reference,elapsed_s=wall,windows_s=sum(times),
                integrity_s=integrity_s,ready_s=data[1]["ready_s"],peak_rss=max(r["rss"] for r in monitors),
                worst_wake_ms=distribution(r["wake"] for r in monitors)["max"],
                invalid_windows=[r["stage"] for r in monitors if not r["eligible"]],
                serving_gain=False,gpu_measured=False)


def verify_archives(sets,raw,dispatch,reconciled):
    """An advisory score never substitutes for original job and byte evidence."""
    require(raw is not None and len(raw)==2 and dispatch and reconciled,"missing original bytes or receipts")
    from .receipts import verify_archived
    revision=sets[0][0]["configuration"]["revision"]
    verify_archived("guidance", revision, reconciled)
    require(dispatch["revision"]==reconciled["revision"]==revision and len(reconciled["receipts"])==2
            and len({r["id"] for r in reconciled["receipts"]})==2
            and type(reconciled["review"]) is int and reconciled["review"]>0
            and re.fullmatch("[0-9a-f]{40}",reconciled["source"]),"wrong verification source")
    assignment={d[0]["configuration"]["panel"]:d[0]["configuration"]["run"] for d in sets}
    require(identity(dispatch["assignments"])==identity(assignment) and assignment["a"]<assignment["b"],
            "different first assignments")
    index={}
    for rows,body in zip(sets,raw,strict=True):
        cfg=rows[0]["configuration"]
        letter=cfg["panel"]
        [proof]=[r for r in reconciled["receipts"] if r["run"]==assignment[letter]]
        require(type(body) is bytes and hashlib.sha256(body).hexdigest()==proof["sha256"]
                and proof["sha256"]==pilot.host_calls.record_digest(rows)
                and proof["file"]=="guidance.jsonl" and proof["archive"]==f"disconnected-qwen35-08b-guidance-{letter}"
                and proof["outcome"]=="success" and proof["revision"]==revision and proof["records"]==len(rows)
                and type(proof["attempt"]) is int and proof["attempt"]==1 and identity(proof["assignments"])==identity(assignment)
                and type(proof["id"]) is int and proof["id"]>0 and type(proof["bytes"]) is int and proof["bytes"]>0
                and re.fullmatch("sha256:[0-9a-f]{64}",proof["digest"]),"wrong archive or changed bytes")
        index[letter]=proof["job"]
    return index


def compare(sets,manifest,*,index=None,raw=None,dispatch=None,reconciled=None):
    require(len(sets)==2 and {d[0]["configuration"]["panel"] for d in sets}=={"a","b"} and
            len({d[0]["configuration"]["revision"] for d in sets})==1 and
            all(len({d[1][k] for d in sets})==2 for k in ("seed","session_hash")),"two fresh jobs required")
    study=sets[0][0]["configuration"]["study"]
    require(all(d[0]["configuration"]["study"]==study for d in sets),"different studies")
    if study==GUIDANCE["study"]:
        verified=verify_archives(sets,raw,dispatch,reconciled)
        require(all(verified[r["panel"]]==r["job"] for r in manifest["jobs"]),"wrong archive job")
    if index is None:
        index=strict_json((repeat.ROOT/"runs.json").read_bytes())
    require(len(manifest["jobs"])==2 and len({r["job"] for r in manifest["jobs"]})==2
            and len({r["run"] for r in manifest["jobs"]})==2,"two distinct job receipts required")
    for rows in sets:
        cfg=rows[0]["configuration"]
        [receipt]=[r for r in manifest["jobs"] if r["panel"]==cfg["panel"]]
        expected=dict(panel=cfg["panel"],revision=cfg["revision"],attempt=1,run=cfg["run"],job=receipt["job"],
                      records=len(rows),outcome="success",artifact=study+".jsonl",
                      sha256=pilot.host_calls.record_digest(rows))
        recorded=index.get("serving/"+study+"-"+cfg["panel"]+".jsonl")
        require(type(receipt["job"]) is int and receipt["job"]>0 and identity(receipt)==identity(expected)
                and manifest["revision"]==cfg["revision"] and
                identity(recorded)==identity({k:v for k,v in expected.items() if k not in ("attempt","panel")}),
                "incorrect source, outcome or ledger")
    reports=list(map(grade,sets))
    questions={(r["function"],tuple(r["expected"])) for d in sets for x in d
               if (r:=x.get("offer")) and r["stage"] not in ("start","end")}
    if study==GUIDANCE["study"]:
        remaining={(a,b) for a in range(10) for b in range(10) if ("read_item",(a,b)) not in excluded(True)}
        require(len(questions)==108 and {args for name,args in questions if name=="read_item"}==remaining
                and len(remaining)==28,"missing or shared edge cases")
    else:
        require(len(questions)==104,"shared questions")
    return dict(offers=sum(r["offers"] for r in reports),questions=len(questions),serving_gain=False,gpu_measured=False,
                eligible_for_installed_test=all(r["passed"] for r in reports) and
                                           reports[0]["reference"]==reports[1]["reference"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",nargs="+",type=Path)
    p.add_argument("--home",type=Path)
    p.add_argument("--panel",choices=("a","b"))
    p.add_argument("--manifest",type=Path)
    p.add_argument("--extension",action="store_true",help="collect the fixed follow-up on digits and repeated values")
    args=p.parse_args()
    if args.home:
        require(len(args.ledger)==1 and args.panel,"one new panel required")
        run(args.home.resolve(),args.ledger[0],args.panel,args.extension)
    raw=[path.read_bytes() for path in args.ledger]
    datasets=[list(map(strict_json,body.splitlines())) for body in raw]
    if len(datasets)==1:
        report=grade(datasets[0])
    else:
        require(args.manifest,"two-job comparison needs the original job manifest")
        def evidence(name):
            return strict_json((repeat.ROOT/("qualification/guidance-"+name+".json")).read_bytes())
        verification=(dict(raw=raw,dispatch=evidence("dispatch"),reconciled=evidence("records"))
                      if datasets[0][0]["configuration"]["study"]==GUIDANCE["study"] else {})
        report=compare(datasets,strict_json(args.manifest.read_bytes()),**verification)
    print(json.dumps(report,indent=2,sort_keys=True))
