"""Check numerical state in a new two-slot context linked to the tested server libraries."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import re
import secrets
import subprocess
import tempfile
import time

from reflow import engine
from reflow.client import strict_json
from reflow.protocols import require
from . import live_slots as live
from .measure import file_hash, identity

ROOT=Path(__file__).resolve().parents[1]
LINK=ROOT/"evidence/mac/native/live-slots-link.json"
TEMPLATE=Path(__file__).with_name("slot_context.cpp.in")
BASE=Path(__file__).with_name("cpu_probe.cpp")
PROMPTS={"x":"1 + 2 = ","y":"2 + 2 = ","z":"1 + 3 = "}
ORDER=("cancel","finish","x","y","z","split")
SPEC=dict(study="slot-math", rounds=3, device="cpu", threads=[1,4], slots=2, context=4096,
          batch=512, ubatch=512, weights=live.SPEC["weights"], prompts=PROMPTS, deadline_s=None,
          link="335644f60be9cd67e4a47239fad826fa32629148c50ce9d8b1d93e715be91c5f")


def source():
    """Retain the old numerical probe's token, KV and logit operations verbatim."""
    require(file_hash(BASE)=="d0ee0406817558bfb2797dab949638535a1cc7dc5b720fc7259233f6e23a8a0c",
            "changed probe")
    body=BASE.read_text(encoding="utf-8")
    helpers=body[:body.index("static void quiet(")]
    loop=body[body.index("    auto *batch = "):body.index("    llama_free(ctx);")]
    before="            const int before ="
    tail=' << before << "}'
    require(loop.count(before)==loop.count(tail)==1,"changed sequence report")
    loop=loop.replace(before,"            const auto rss_before = resident_bytes();\n"+before)
    loop=loop.replace(tail,' << before\n'
            '                      << ",\\"positions\\":[" << llama_memory_seq_pos_max(memory, 0)+1\n'
            '                      << "," << llama_memory_seq_pos_max(memory, 1)+1 << "]"\n'
            '                      << ",\\"rss\\":[" << rss_before << "," << resident_bytes() << "]}')
    doc=TEMPLATE.read_text(encoding="utf-8")
    return doc.replace("// @probe-helpers",helpers.rstrip()).replace("    // @probe-loop",loop.rstrip()).encode()

def plan():
    for n in range(SPEC["rounds"]):
        yield from ((n,arm) for arm in ORDER[::1 if n%2==0 else -1])


def commands(arm):
    """Each step specifies the exact evaluated token count and output locations."""
    require(arm in ORDER,"unknown observation")
    def begin(label,slot=0,cache=False,hit=0):
        return (f"begin {slot} {int(cache)} {PROMPTS[label].encode().hex()}",dict(prompt=6,hit=hit))
    def step(n,*outputs,limit=512):
        return (f"step {limit}",dict(tokens=n,outputs=list(outputs)))
    def end(before,other,slot=0,clear=False):
        retained=0 if clear else before
        return (("cancel " if clear else "finish ")+str(slot),
                dict(retained=retained,kv_before=before,positions=[retained,other][::1-2*slot]))
    if arm in PROMPTS or arm=="split":
        label="z" if arm=="split" else arm
        slot=int(label=="y")
        yield begin(label,slot)
        if arm=="split":
            yield step(3,limit=3)
        yield step(3 if arm=="split" else 6,(slot,label))
        yield step(1,(slot,label))
        if slot:
            yield step(1,(slot,label))
        yield end(7+slot,0,slot)
        return
    clear=arm=="cancel"
    yield begin("x")
    yield begin("y",1)
    yield step(12,(0,"interrupted"),(1,"survivor"))
    yield step(2,(0,"interrupted"),(1,"survivor"))
    yield end(7,7,clear=clear)
    yield step(1,(1,"survivor"))
    yield end(8,0 if clear else 7,1)
    yield begin("x",cache=clear)
    yield step(6,(0,"replay"))
    yield step(1,(0,"replay"))
    yield end(7,8)
    yield begin("z",cache=True,hit=3)
    yield step(3,(0,"reused"))
    yield step(1,(0,"reused"))
    yield end(7,8)
    yield begin("z")
    yield step(2,limit=2)
    yield end(2,8,clear=clear)
    yield begin("z",cache=clear)
    yield step(6,(0,"prefill"))
    yield step(1,(0,"prefill"))
    yield end(7,8)


def execute(home, probe, info, options, arm):
    import resource
    with tempfile.NamedTemporaryFile(dir=home, mode="w", encoding="ascii") as key, tempfile.TemporaryFile(dir=home) as log:
        key.write(secrets.token_hex(32)+"\n")
        key.flush()
        cmd,env=engine.launch(home,info,live.WORK,"cpu",Path(key.name),9527,**options)
        cmd[0]=str(probe)
        start=time.monotonic()
        with subprocess.Popen(cmd,cwd=home,env=env,bufsize=0,stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=log) as proc:
            try:
                stream=live.SlotStream(proc)
                hello=strict_json(stream.read())
                require(hello==dict(ready=True,slots=2,loaded_hex=[]),"unexpected context or dynamic libraries")
                ready=time.monotonic()-start
                steps=[]
                for command,_ in commands(arm):
                    stream.send(command)
                    item=strict_json(stream.read())
                    # Keep only identifiers and fingerprints of synthetic token pieces.
                    for sample in item.get("results",[]):
                        sample["piece"]=identity(sample.pop("bytes"))
                    steps.append(item)
                stream.send("quit")
                proc.stdin.close()
                require(proc.wait(timeout=120)==0,"unclean server context shutdown")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        return dict(ready_s=ready,wall_s=time.monotonic()-start,steps=steps,
                    peak_child=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)


def link_check(link):
    require(file_hash(LINK)==SPEC["link"],"handler link changed")
    original=strict_json(LINK.read_bytes())
    require(link["archives"]==original["archives"] and link["inputs"]==original["inputs"]
            and len(link["archives"])==14 and link["cpp"]==sha256(source()).hexdigest()
            and re.fullmatch("[0-9a-f]{64}",link["binary"]),"different native libraries or instrument")


def collect(home,probe,ledger):
    require(platform.system()=="Darwin" and platform.machine()=="arm64","Apple Silicon CPU control only")
    link=strict_json((probe.parent/"link.json").read_bytes())
    link_check(link)
    info=live.native.Library(home).load(live.MODEL)
    model=live.native.Library(home).path(live.MODEL)
    folder=probe.parent/"reflow/bin"
    options=dict(bin_dir=folder,threads=1,batch_threads=4)
    def checked():
        return (info["engine"]=="llama" and file_hash(model)==info["sha256"]==SPEC["weights"]
                and file_hash(folder/"llama-server")==link["inputs"]["sha256"]
                and file_hash(probe)==link["binary"])
    require(checked(),"changed worker")
    forecast=live.native.describe(home,live.MODEL,live.WORK,"cpu",**options)
    require(forecast["fit"]=="likely","insufficient memory")
    with ledger.open("x",encoding="ascii") as f:
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=SPEC,link=link,driver=file_hash(__file__),
                  forecast={k:forecast[k] for k in ("fit","ram_available","ram_needed","workload")}))
        total=0
        try:
            for n,arm in plan():
                row=execute(home,probe,info,options,arm)
                emit(dict(round=n,arm=arm,**row))
                total+=1
                unpack(arm,row)
            emit(dict(stable=checked()))
        except Exception as exc:
            emit(dict(stopped=total,error=type(exc).__name__,remaining=len(list(plan()))-total))
            raise


def positive(x):
    return type(x) in (float,int) and 0<x<math.inf


def unpack(arm,row):
    require(positive(row["ready_s"]) and positive(row["wall_s"]) and row["wall_s"]>row["ready_s"]
            and type(row["peak_child"]) is int and row["peak_child"]>0,"invalid process clock")
    seq={}
    transitions=[]
    for (command,expected),item in zip(commands(arm),row["steps"],strict=True):
        if "tokens" in expected:
            require(set(item)=={"tokens","results","process_ms","rss_bytes"}
                    and type(item["tokens"]) is int and item["tokens"]==expected["tokens"]
                    and positive(item["process_ms"]) and type(item["rss_bytes"]) is int
                    and item["rss_bytes"]>0,"misaligned batch")
            for sample,(slot,phase) in zip(item["results"],expected["outputs"],strict=True):
                require(set(sample)=={"piece","slot","token","logit","fingerprint","eog"}
                        and sample["slot"]==slot and type(sample["slot"]) is type(sample["token"]) is int
                        and sample["token"]>=0 and type(sample["logit"]) in (float,int) and math.isfinite(sample["logit"])
                        and sample["eog"] is False and re.fullmatch("[a-f0-9]{64}",sample["piece"])
                        and re.fullmatch("[a-f0-9]{1,16}",sample["fingerprint"]),"incorrect output row")
                seq.setdefault(phase,[]).append(sample)
        elif "positions" in expected:
            before,after=item["rss"]
            require(all(type(v) is int and v>0 for v in (before,after))
                    and identity({k:v for k,v in item.items() if k!="rss"})==identity(expected),
                    "unexpected sequence state")
            if command.startswith("cancel"):
                transitions.append(dict(removed=item["kv_before"],resident_before=before,resident_after=after))
        else:
            require(identity(item)==identity(expected),"unexpected prefix")
    return seq,transitions

REFERENCES={"interrupted":"x","survivor":"y","replay":"x","reused":"z","prefill":"z"}


def compare(left,right):
    return {name:dict(samples=len(left[name]),
                      same_tokens=sum(a["token"]==b["token"] for a,b in zip(values,right[name],strict=True)),
                      same_records=sum(a==b for a,b in zip(values,right[name],strict=True)))
            for name,values in left.items()}


def grade(rows):
    head=rows[0]
    require(head["configuration"]==SPEC and file_hash(__file__)==head["driver"],"changed driver")
    link_check(head["link"])
    p=head["forecast"]
    require(p["fit"]=="likely" and p["workload"]==vars(live.WORK)
            and p["ram_available"]>=p["ram_needed"]+live.WORK.reserve,"unsupported fit")
    require(len(rows)==len(list(plan()))+2 and rows[-1]=={"stable":True},"incomplete numerical control")
    processes={}
    transitions=[]
    for key,row in zip(plan(),rows[1:-1],strict=True):
        n,arm=key
        require((row["round"],row["arm"])==key,"changed trial order")
        processes[key],clears=unpack(arm,row)
        transitions.extend(dict(round=n,**c) for c in clears)
    checks=[]
    for n in range(SPEC["rounds"]):
        cleared=processes[n,"cancel"]
        ended=processes[n,"finish"]
        refs={name:processes[n,key][key] for name,key in REFERENCES.items()}
        checks.append(dict(round=n,matched_shape=compare(cleared,ended),fresh=compare(cleared,refs),
                           fresh_split=compare({"reused":cleared["reused"]},{"reused":processes[n,"split"]["z"]}),
                           repeat=compare(cleared,processes[0,"cancel"]) if n else None))
    require(len(transitions)==6,"missing removal")
    all_match=all(c["samples"]==c["same_records"] for row in checks
                  for key in ("fresh","matched_shape","fresh_split","repeat") for c in (row[key] or {}).values())
    return dict(processes=len(processes),checks=checks,cancellations=transitions,all_match=all_match,
                peak_child=max(r["peak_child"] for r in rows[1:-1]),
                wall_s=sum(r["wall_s"] for r in rows[1:-1]),credited_free_bytes=0,
                serving_gain=False,change_default=False,gpu_measured=False)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ledger",type=Path)
    ap.add_argument("--probe",type=Path)
    ap.add_argument("--home",type=Path)
    opts=ap.parse_args()
    if opts.probe or opts.home:
        require(opts.probe and opts.home,"supply both the verified client and the private model home")
        collect(opts.home.resolve(),opts.probe.resolve(),opts.ledger)
    print(json.dumps(grade(list(map(strict_json,opts.ledger.read_bytes().splitlines()))),
                     indent=2,sort_keys=True,allow_nan=False))
