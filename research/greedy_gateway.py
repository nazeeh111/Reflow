"""Benchmark-only Responses controls and numeric observations for isolated Codex jobs."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import time

from reflow import cli
from reflow.client import strict_json
from reflow.events import Completion
from reflow.protocols import require
from reflow.server import Gateway, MAX_BODY, Problem, headers
from tools.offline_codex import isolation
from .codex_pairs import FrozenStart, SETTINGS
from .measure import identity
from . import matched_turn

CONTROLS = dict(SETTINGS)
ECHO = ("temperature", "top_p", "max_output_tokens")


class PairedPrompts:
    """Share the first tool-free CLI input across caps inside a disposable job."""
    def __init__(self, plan):
        cfg = strict_json(plan.read_bytes())
        self.templates = {item: FrozenStart(item) for item in cfg["commands"]}
        self.folder = plan.parent
        self.record = cfg["record"]
        self.paired = cfg["paired"]
        self.seen = set()

    def apply(self, message):
        # The question contains one designated command. Subsequent tool results
        # must stay live, with their original call IDs, order and contents.
        incoming = json.dumps(message["input"])
        matches = [cmd for cmd in self.templates if cmd in incoming]
        require(len(matches) == 1, "ambiguous planner question")
        cmd = matches[0]
        prompt = self.templates[cmd]
        path = self.folder / identity(cmd)
        first = cmd not in self.seen
        if first and not self.record:
            prompt.template = strict_json(path.read_bytes())
        outgoing = prompt.apply(message, first)
        if first and self.record:
            with path.open("x", encoding="utf-8") as f:
                json.dump(outgoing, f, allow_nan=False)
        projection=None
        if self.paired and not first:
            outgoing,projection=matched_turn.render(outgoing,len(prompt.template["input"]),cmd)
        self.seen.add(cmd)
        return outgoing, identity(cmd), first, projection


def samples(body, prompts=None):
    """Retain no prompt, tool arguments, identifiers, credentials or full reply."""
    incoming = strict_json(body)
    require(incoming.get("stream") is True and isinstance(incoming.get("input"), list),
            "expected streaming Responses input")
    supplied = [k for k in CONTROLS if k in incoming]
    outbound = dict(incoming, **CONTROLS)
    client_hash = identity(incoming["input"])
    command, first, projection = None, None, None
    issue=0
    if prompts is not None:
        try:
            outbound, command, first, projection = prompts.apply(outbound)
        except (KeyError, TypeError, ValueError, RuntimeError, OSError, AttributeError, IndexError) as error:
            # Preserve the live request on a failed pairing and withhold credit.
            stages=("ambiguous planner question","one command required","unmatched call","unmatched command",
                    "unexpected tool content","incomplete execution","unexpected plan")
            issue=1+stages.index(str(error)) if str(error) in stages else 8
    wire = json.dumps(outbound, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    require(len(wire) <= MAX_BODY, "oversized benchmark request")
    extra=dict(projection=projection,argument_events=0,text_events=0,first_kind=None,issue=issue) if prompts and prompts.paired else {}
    return wire, dict(**extra,command=command, first=first, client_hash=client_hash, supplied=supplied, controls=CONTROLS, wire=sha256(wire).hexdigest(),
                      input_hash=identity(outbound["input"]), tools_hash=identity(outbound.get("tools")),
                      status=None, queue_ms=None, first_ms=None, events=0, max_gap_ms=None,
                      created=None, completed=None, terminal_ms=None, elapsed_ms=None,
                      input_tokens=None, output_tokens=None, cached_tokens=None, invalid=False)


def echo(response):
    # The worker projects these three request fields. It does not echo seed.
    return {k: v if type(v) in (int,float) and abs(v)<=1<<20 else None
            for k in ECHO for v in [response.get(k)]}


class Events(Completion):
    def __init__(self, chunked, note, start):
        super().__init__(chunked)
        self.note, self.start, self.last = note, start, None

    def accept(self, event):
        note=self.note
        t=(time.monotonic()-self.start)*1000
        kind=event.get("type")
        if kind in ("response.output_text.delta","response.function_call_arguments.delta"):
            if not event.get("delta"):
                return
            require(self.created and isinstance(event["delta"],str),"missing creation or text")
            if self.last is None:
                note["first_ms"]=t
                if "first_kind" in note:
                    note["first_kind"]="text" if kind=="response.output_text.delta" else "argument"
            else:
                note["max_gap_ms"]=max(note["max_gap_ms"] or 0,t-self.last)
            self.last=t
            note["events"]+=1
            if "first_kind" in note:
                field="text_events" if kind=="response.output_text.delta" else "argument_events"
                note[field]+=1
        elif kind=="response.created":
            require(not self.created,"duplicate creation")
            obj=event["response"]
            self.response_id=obj["id"]
            require(isinstance(self.response_id,str) and self.response_id.strip(),"missing stream identity")
            note["created"]=echo(obj)
            self.created=True
        elif kind=="response.completed":
            obj=event["response"]
            require(self.created and self.response_id==obj["id"] and obj["status"]=="completed"
                    and isinstance(obj["output"],list),
                    "different stream")
            note["completed"]=echo(obj)
            note["terminal_ms"]=t
            usage=obj["usage"]
            for key,n in (("input_tokens",usage["input_tokens"]),("output_tokens",usage["output_tokens"]),
                          ("cached_tokens",usage["input_tokens_details"]["cached_tokens"])):
                require(type(n) is int and n>=0,"invalid usage")
                note[key]=n
            self.done=True
        elif kind in ("error","response.incomplete","response.failed"):
            note["invalid"]=True
            self.done=True

    def events(self, data):
        self.line.extend(data)
        while (pos:=self.line.find(b"\n"))>=0:
            line=self.line[:pos].rstrip(b"\r")
            del self.line[:pos+1]
            if line.startswith(b"data:"):
                self.data.extend(line[5:].lstrip()+b"\n")
            elif not line and self.data:
                self.accept(strict_json(self.data))
                self.data.clear()
                if self.done:
                    return True
            require(len(self.data)<=self.LIMIT,"oversized observation")
        require(len(self.line)<=self.LIMIT,"oversized line")
        return False


class Tee:
    """Read the same headers and event bytes that the application sends to Codex."""
    def __init__(self, writer, note, start):
        self.writer, self.note, self.start=writer,note,start
        self.events=None

    def write(self,data):
        self.writer.write(data)
        if self.note["invalid"]:
            return
        try:
            if self.events is None:
                status,fields=headers(data)
                self.note["status"]=int(status.split()[1])
                self.note["queue_ms"]=float(fields[b"x-reflow-queue-ms"])
                self.events=Events(fields.get(b"transfer-encoding")==b"chunked",self.note,self.start)
            else:
                self.events.feed(data)
                if self.events.done and self.note["completed"] is None:
                    self.note["invalid"]=True
        except (IndexError,KeyError,ValueError,TypeError,AttributeError,OverflowError,Problem):
            self.note["invalid"]=True

    async def drain(self):
        await self.writer.drain()


class Measured(Gateway):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.identity["sampling_calls"]=[]
        self.prompts=PairedPrompts(Path(os.environ["REFLOW_GREEDY_PLAN"]))

    async def forward(self,writer,method,path,body,start,sent,progress,deadline):
        if method!="POST" or path!="/v1/responses":
            return await super().forward(writer,method,path,body,start,sent,progress,deadline)
        wire,note=samples(body,self.prompts)
        self.identity["sampling_calls"].append(note)
        try:
            await super().forward(Tee(writer,note,start),method,path,wire,start,sent,progress,deadline)
        finally:
            note["elapsed_ms"]=(time.monotonic()-start)*1000


def main():
    require(os.environ.get("REFLOW_PUBLIC_TEST")=="1" and isolation() and os.geteuid()!=0 and os.environ.get("REFLOW_GREEDY_PLAN")
            and os.environ.get("EXPERIMENT") in ("codex-greedy-a","codex-greedy-b","codex-matched-a","codex-matched-b"),"isolated study only")
    previous=cli.Gateway
    cli.Gateway=Measured
    try:
        return cli.main()
    finally:
        cli.Gateway=previous


if __name__=="__main__":
    raise SystemExit(main())
