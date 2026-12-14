"""Exercise the compiled portable server's real streaming handlers without HTTP."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import io
import json
import os
from pathlib import Path
import select
import secrets
import subprocess
import sys
import tempfile
import time

from reflow import engine, conformance
from reflow.cli import describe
from reflow.client import sse
from reflow.models import Library
from reflow.plan import Workload
from reflow.protocols import PATHS, decode, payload, require
from .measure import Pulse, distribution, file_hash, identity
from .replay_cpu import MODEL


class Stream:
    """Framed messages keep SSE newlines intact. Stop requesting chunks on close."""
    def __init__(self,proc):
        self.proc=proc
        self.pending=bytearray()
        self.calls=[]

    def read(self,n=None):
        deadline=time.monotonic()+180
        while (n is None and b"\n" not in self.pending) or (n is not None and len(self.pending)<n):
            ready,_,_=select.select([self.proc.stdout],[],[],max(0,deadline-time.monotonic()))
            if not ready:
                raise TimeoutError("no route progress")
            data=os.read(self.proc.stdout.fileno(),65536)
            if not data:
                raise EOFError("handler exited")
            self.pending.extend(data)
        if n is None:
            n=self.pending.index(b"\n")+1
        out=bytes(self.pending[:n])
        del self.pending[:n]
        return out

    def send(self,text):
        self.proc.stdin.write((text+"\n").encode("ascii"))
        self.proc.stdin.flush()

    def request(self,api,body):
        require(body.get("stream") is True and api in PATHS,"unexpected request")
        start=time.monotonic()
        record=dict(request=identity(body),chunks=0,events=0,closed=False)
        self.calls.append(record)
        self.send(PATHS[api])
        self.send(json.dumps(body))
        more=False
        end=None
        try:
            while True:
                parts=self.read().split()
                if len(parts)==2 and parts[0]==b"NONSTREAM":
                    record["status"]=int(parts[1])
                    raise ValueError("expected a streaming response")
                require(len(parts)==4 and parts[0]==b"CHUNK" and parts[2] in (b"0",b"1"),
                        "invalid stream framing")
                more=parts[2]==b"1"
                record["status"]=int(parts[1])
                size=int(parts[3])
                require(0<=size<=4<<20,"invalid chunk size")
                chunk=self.read(size)
                record["chunks"]+=1
                for event in sse(io.BytesIO(chunk)):
                    record["events"]+=1
                    yield event
                if not more:
                    break
                self.send("next")
                more=False
        finally:
            if more:
                self.send("stop")
            end=self.read().strip()
            record["closed"]=end==b"CLOSED"
            record["elapsed_s"]=time.monotonic()-start
            require(end==(b"CLOSED" if more else b"END"),"response not released")


def suite(stream,model,emit):
    modes=("text","schema","tools","cancel")
    for i in range(3):
        for k in range(4):
            for j,api in enumerate(PATHS):
                mode=modes[(i+j+k)%4]
                stream.calls=[]
                result=dict(round=i,api=api,mode=mode,calls=stream.calls)
                def call(body):
                    return stream.request(api,body)
                try:
                    if mode=="cancel":
                        # Preserve the first answer even if its content is wrong.
                        query=payload(api,model,"Answer with the single digit 6 and no other text.")
                        with closing(call(query)) as events:
                            before=decode(events,api)
                        result["initial"]=identity(before)
                        result["first_correct"]=before["text"].strip()=="6" and not before["calls"]
                        with closing(call(payload(api,model,"Count from one to one hundred in words."))) as events:
                            for event in events:
                                require(isinstance(event,dict) and not event.get("error")
                                        and event.get("type") not in ("message_stop","message_delta","response.completed",
                                                                      "response.failed","response.incomplete","error")
                                        and not any(v.get("finish_reason") for v in event.get("choices",[])),
                                        "terminal event before cancellation")
                                if (any((v.get("delta") or {}).get("content") for v in event.get("choices",[]))
                                        or event.get("type")=="response.output_text.delta" and event.get("delta")
                                        or event.get("type")=="content_block_delta"
                                        and event["delta"].get("type")=="text_delta" and event["delta"].get("text")):
                                    break
                            else:
                                raise ValueError("no visible delta")
                        with closing(call(query)) as events:
                            after=decode(events,api)
                        result["after"]=identity(after)
                        require([r["closed"] for r in stream.calls]==[False,True,False] and before==after
                                and result["first_correct"],"cancellation or answer mismatch")
                    else:
                        conformance.check(call,api,model,mode)
                    require(all(r["status"]==200 and r["events"]>0 for r in stream.calls),"no events")
                    result["passed"]=True
                except (KeyError,ValueError,TypeError,IndexError) as exc:
                    result.update(passed=False,error=type(exc).__name__)
                emit(result)


@contextmanager
def handlers(home,info,binary,work,options,*,plain=False):
    """Use a dedicated temporary key file. No shared profile or listener."""
    with tempfile.NamedTemporaryFile(dir=home,mode="w",encoding="ascii") as key:
        key.write(secrets.token_hex(32)+"\n")
        key.flush()
        cmd,env=engine.launch(home,info,work,"cpu",Path(key.name),9527,**options)
        cmd[0]=str(binary)
        if plain:
            cmd.append("--no-repack")
        started=time.monotonic()
        proc=subprocess.Popen(cmd,env=env,cwd=home,stdout=subprocess.PIPE,stdin=subprocess.PIPE,bufsize=0)
        try:
            stream=Stream(proc)
            require(stream.read()==b"READY\n","model did not start")
            yield stream,time.monotonic()-started
            proc.stdin.close()
            require(proc.wait(timeout=45)==0,"unclean server shutdown")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdin.close()
            proc.stdout.close()


def exercise(home,name,binary,path,*,plain=False):
    import resource
    require(sys.platform=="darwin","RSS accounting requires Darwin")
    work=Workload(4096,2,512)
    options=dict(bin_dir=binary.parent/"reflow/bin",threads=1,batch_threads=4)
    info=Library(home).load(name)
    require(info["sha256"]==MODEL and info["engine"]=="llama","use the licensed local reference file")
    plan=describe(home,name,work,"cpu",**options)
    require(plan["fit"]=="likely","insufficient headroom for this replay")
    def inputs():
        return dict(binary=file_hash(binary),model=file_hash(Library(home).path(name)),
                    server=file_hash(engine.executable("llama",options["bin_dir"])),
                    source=file_hash(Path(__file__).with_suffix(".cpp")),driver=file_hash(Path(__file__)))
    original=inputs()
    with path.open("x",encoding="ascii",newline="\n") as file:
        def emit(item):
            print(json.dumps(item,sort_keys=True,separators=(",",":"),allow_nan=False),file=file,flush=True)
        emit(dict(inputs=original,plan={k:plan[k] for k in ("fit","workload","ram_needed","ram_available")},
                  threads=[1,4],model=name,device="cpu",transport="handler",http=False,
                  setting="plain" if plain else "default"))
        with Pulse() as timer, handlers(home,info,binary,work,options,plain=plain) as (stream,ready):
            emit(dict(ready_s=ready))
            suite(stream,name,emit)
        emit(dict(stable=inputs()==original,host_wake_ms=distribution(timer.delay),
                  process_peak_rss=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home",type=Path)
    parser.add_argument("name")
    parser.add_argument("binary",type=Path)
    parser.add_argument("ledger",type=Path)
    parser.add_argument("--no-repack",action="store_true",help="test the alternate CPU buffer path")
    args=parser.parse_args()
    exercise(args.home.resolve(),args.name,args.binary.resolve(),args.ledger,plain=args.no_repack)
