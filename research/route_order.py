"""First and repeated ordered lookups in fresh portable CPU processes."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from contextlib import closing
import json
import math
from pathlib import Path
import re
import sys

from reflow.protocols import require
from . import portable_routes as r


def order():
    for i in range(3):
        for j,api in enumerate(list(r.PATHS)[i:]+list(r.PATHS)[:i]):
            for mode in ("default","plain")[::1 if (i+j)%2==0 else -1]:
                yield i,api,mode


def query(api,model):
    return r.payload(api,model,"Call lookup twice in order, first n=4 then n=7.","tools")


def measure(stream,api,name,i):
    request=query(api,name)
    before=len(stream.calls)
    mark=dict(repeat=i,api=api,request=r.identity(request))
    try:
        with closing(stream.request(api,request)) as pipe:
            events=list(pipe)
        reply=r.decode(events,api)
        calls=reply["calls"]
        mark.update(events=len(events),text=r.identity(reply["text"]),
                    arguments=[c["arguments"]["n"] if set(c["arguments"])=={"n"}
                               and type(c["arguments"]["n"]) is int else None for c in calls],
                    expected_function=[c["name"]=="lookup" for c in calls],
                    ids=[r.identity(c["id"]) for c in calls])
    except (ValueError,TypeError,KeyError,IndexError) as exc:
        mark.update(error=type(exc).__name__)
    require(len(stream.calls)==before+1,"lost attempted lookup")
    mark["attempt"]=stream.calls[-1]
    mark["correct"]=correct(mark)
    return mark


def correct(item):
    obs=item["attempt"]
    return bool("error" not in item and item["arguments"]==[4,7]
                and all(type(n) is int for n in item["arguments"])
                and item["expected_function"]==[True,True] and len(item["ids"])==len(set(item["ids"]))==2
                and all(re.fullmatch("[a-f0-9]{64}",k) for k in item["ids"])
                and obs["status"]==200 and not obs["closed"] and item["events"]==obs["events"]>0)


def collect(home,name,binary,out):
    work=r.Workload(4096,2,512)
    options=dict(bin_dir=binary.parent/"reflow/bin",threads=1,batch_threads=4)
    info=r.Library(home).load(name)
    require(info["sha256"]==r.MODEL and info["engine"]=="llama","unverified model")
    plan=r.describe(home,name,work,"cpu",**options)
    require(plan["fit"]=="likely","insufficient host headroom")
    def inputs():
        return dict(weights=r.file_hash(r.Library(home).path(name)),binary=r.file_hash(binary),
                    driver=r.file_hash(Path(__file__)),support=r.file_hash(Path(r.__file__)),
                    cpp=r.file_hash(Path(r.__file__).with_suffix(".cpp")))
    initial=inputs()
    with out.open("x",encoding="ascii",newline="\n") as f:
        def emit(item):
            print(json.dumps(item,sort_keys=True,separators=(",",":"),allow_nan=False),file=f,flush=True)
        emit(dict(inputs=initial,workload=plan["workload"],model=name,threads=[1,4],device="cpu",http=False))
        for i,api,mode in order():
            with r.handlers(home,info,binary,work,options,plain=mode=="plain") as (stream,seconds):
                emit(dict(process=i,api=api,setting=mode,ready_s=seconds))
                for j in range(2):
                    emit(measure(stream,api,name,j))
        emit(dict(stable=inputs()==initial))


def review(rows):
    require(len(rows)==56 and rows[-1]["stable"] is True,"missing responses or changed inputs")
    header=rows[0]
    require(header["inputs"]["weights"]==r.MODEL and header["device"]=="cpu" and header["http"] is False
            and header["threads"]==[1,4] and header["workload"]==asdict(r.Workload(4096,2,512)),
            "unmatched settings")
    counts=Counter()
    answers=Counter()
    errors=Counter()
    for k,(i,api,mode) in enumerate(order()):
        trial=rows[1+3*k]
        require((trial["process"],trial["api"],trial["setting"])==(i,api,mode)
                and 0<trial["ready_s"]<math.inf,"unexpected process order")
        for j,item in enumerate(rows[2+3*k:4+3*k]):
            key="/".join((mode,api,("first","repeat")[j]))
            obs=item["attempt"]
            require(item["api"]==api and item["repeat"]==j and 0<obs["elapsed_s"]<math.inf and
                    obs["request"]==item["request"]==r.identity(query(api,header["model"]))
                    and item["correct"] is correct(item),"changed request or outcome")
            counts[key]+=1
            answers[key]+=int(item["correct"])
            if not item["correct"]:
                missing=(item.get("expected_function")==[True] and item.get("arguments")==[4])
                errors["second missing" if missing else "other"]+=1
    require(len(counts)==12 and set(counts.values())=={3},"incomplete profiles")
    return dict(offers=sum(counts.values()),correct=sum(answers.values()),successes=answers,errors=errors,
                performance_claim=False,deploy=False,gpu=False)


if __name__=="__main__":
    if len(sys.argv)==5:
        collect(Path(sys.argv[1]).resolve(),sys.argv[2],Path(sys.argv[3]).resolve(),Path(sys.argv[4]))
    elif len(sys.argv)!=2:
        raise SystemExit("supply [home name trusted-probe] ledger")
    print(json.dumps(review(list(map(json.loads,Path(sys.argv[-1]).read_bytes().splitlines()))),sort_keys=True))
