"""Use the pinned CLI and a scripted local server to check the tool envelope. No model."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from reflow import agent
from reflow.models import digest, private_dir, token
from reflow.protocols import require
from reflow.server import MAX_HEADER
from . import greedy, greedy_gateway as gate, matched_turn, project_check as project

CONTEXT=4096
SLOTS=1
TASK=dict(context=CONTEXT,slots=SLOTS)
CMD=" ".join(project.command(CONTEXT,SLOTS))


def response(trial,turn):
    """Make a fixed command and answer for protocol testing only."""
    events=[]
    def add(kind,**kwargs):
        events.append(dict(type=kind,sequence_number=len(events),**kwargs))
    base=dict(id=f"resp_{trial}_{turn}",object="response",created_at=1800000000,
              model=project.MODEL,status="in_progress",output=[],
              **{k:gate.CONTROLS[k] for k in gate.ECHO})
    add("response.created",response=base)
    item_id=("fc_" if turn==0 else "msg_")+str(trial)
    fields=dict(item_id=item_id,output_index=0)
    if turn==0:
        args=json.dumps(dict(cmd=CMD,yield_time_ms=10000))
        item=dict(type="function_call",name="exec_command",call_id=f"call_{trial}",
                  id=item_id,arguments="",status="in_progress")
        add("response.output_item.added",output_index=0,item=item)
        add("response.function_call_arguments.delta",**fields,delta=args)
        add("response.function_call_arguments.done",**fields,arguments=args)
        done=dict(item,status="completed",arguments=args)
    else:
        answer=str(project.expected(CONTEXT,SLOTS))
        item=dict(type="message",id=item_id,role="assistant",status="in_progress",content=[])
        part=dict(type="output_text",text="",annotations=[])
        add("response.output_item.added",output_index=0,item=item)
        add("response.content_part.added",**fields,content_index=0,part=part)
        add("response.output_text.delta",**fields,content_index=0,delta=answer)
        add("response.output_text.done",**fields,content_index=0,text=answer)
        add("response.content_part.done",**fields,content_index=0,part=dict(part,text=answer))
        done=dict(item,status="completed",content=[dict(part,text=answer)])
    add("response.output_item.done",output_index=0,item=done)
    usage=dict(input_tokens=32,input_tokens_details=dict(cached_tokens=0),output_tokens=8,
               output_tokens_details=dict(reasoning_tokens=0),total_tokens=40)
    add("response.completed",response=dict(base,status="completed",output=[done],usage=usage))
    body=b"".join(("event: "+e["type"]+"\ndata: "+json.dumps(e)+"\n\n").encode() for e in events)
    return (b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: "+
            str(len(body)).encode()+b"\r\nConnection: close\r\n\r\n"+body)


class Script:
    def __init__(self,trial):
        self.trial=trial
        self.count=0

    async def connect(self,host,port):
        require(self.count<2,"extra fixture call")
        reader=asyncio.StreamReader()
        reader.feed_data(response(self.trial,self.count))
        self.count+=1
        reader.feed_eof()
        return reader,self

    def write(self,request):
        require(request.startswith(b"POST /v1/responses HTTP/1.1\r\n"),"wrong endpoint")

    async def drain(self):
        pass

    def close(self):
        pass


async def run(root,binary):
    workspace=private_dir(root/"checkout")
    original=project.prepare(workspace)
    group=dict(order=[256,512],tasks=[TASK])
    observed=[]
    for trial,cap in enumerate(group["order"]):
        profile=private_dir(root/f"profile-{cap}")
        config=greedy.configure(root,group,cap,paired=True)
        os.environ["REFLOW_GREEDY_PLAN"]=str(config)
        gateway=gate.Measured(project.MODEL,"magnitude",token(profile),secrets.token_hex(32),
                              1,1,connect=Script(trial).connect)
        async with await asyncio.start_server(gateway.handle,"127.0.0.1",0,limit=MAX_HEADER) as server:
            port=server.sockets[0].getsockname()[1]
            agent.setup(profile,project.MODEL,port)
            try:
                argv,env=agent.command(profile,project.question(CONTEXT,SLOTS),binary,json_events=True)
                env.update(HOME=str(profile),USERPROFILE=str(profile),TMPDIR=str(private_dir(profile/"tmp")))
                process=await asyncio.to_thread(subprocess.run,argv,env=env,cwd=workspace,
                         text=True,stdin=subprocess.DEVNULL,capture_output=True,timeout=90)
            finally:
                agent.undo(profile)
        calls=gateway.identity["sampling_calls"]
        counters={k:getattr(gateway.counters,k) for k in
                  ("responses_started","responses_completed","cancelled","rejected")}
        print("::notice::Scripted CLI",trial,process.returncode,len(calls),
              "issues",*[c["issue"] for c in calls],"deltas",
              *[c["first_kind"] for c in calls],flush=True)
        transcript=dict(project.observe(process.stdout,CONTEXT,SLOTS),exit=process.returncode)
        require(project.credit(transcript,counters,CONTEXT,SLOTS) and project.files(workspace)==original,
                "unverified real command or source change")
        require(all(greedy.valid_call(c) for c in calls) and matched_turn.confirmed(calls,TASK),
                "unsupported tool request or missing typed events")
        observed.append(calls)
    left,right=observed
    require(left[1]["projection"]["raw_result"]!=right[1]["projection"]["raw_result"],
            "no independent raw terminal observations")
    same=[int(a["wire"]==b["wire"]) for a,b in zip(left,right,strict=True)]
    print("::notice::Scripted request equality",*same,"commands 2 models 0",flush=True)
    require(same==[1,1],"fixture inputs differed")


if __name__=="__main__":
    binary=Path("work/codex/codex").resolve()
    require(project.isolation() and os.geteuid()!=0 and digest(binary)==project.CODEX
            and os.environ.get("EXPERIMENT")=="codex-wire" and os.environ.get("REFLOW_PUBLIC_TEST")=="1",
            "verified disconnected CLI required")
    with tempfile.TemporaryDirectory(dir=Path("work/profile").resolve()) as tmp:
        asyncio.run(run(Path(tmp),binary))
    require(project.isolation() and digest(binary)==project.CODEX,"environment changed")
