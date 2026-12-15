"""Ask a real offline Codex to run the public planner from a read-only source copy."""
from __future__ import annotations

import argparse
import hashlib
import re
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time

from reflow import agent
from reflow.client import status_at, strict_json
from reflow.models import CATALOG, Library, digest, private_dir, token
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .code_tasks import simple_commands
from .codex_pairs import BINS, CODEX, MODEL, TreeRSS, WEIGHTS, sha
from .measure import Pulse, distribution, identity
from .protocols import require
from .sampling import valid

ROOT=Path(__file__).resolve().parents[1]
TEST_MODEL="qwen35-08b"
WORKER="eaf95385f8f8edd141a0f5157cfd223534be36c18e905e510a4fcf0f6abcc10f"
SLOTS=(1,2,4)
BUDGET=(90,60,60)


def expected(context,slots):
    require(type(context) is int and 1024<=context<=28672 and type(slots) is int and slots in SLOTS,
            "invalid planner request")
    # Separate oracle for these exact model bytes and the public 256-token alignment.
    require(CATALOG[TEST_MODEL]["kv_bytes"]==12288,"different model geometry")
    return ((context+255)//256)*256*12288*slots


def command(context,slots):
    return ["python3","-B","-m","reflow","--home","state","plan",TEST_MODEL,
            "--context",str(context),"--concurrency",str(slots),"--ram-mib","16384"]


def question(context,slots):
    return ("In this source checkout use the local shell to run the following command once. "
            "Do not edit anything. Report the exact integer value of the top-level kv field in bytes. "
            "Reply with digits only.\n"+" ".join(command(context,slots)))


def matches_plan(plan,context,slots):
    return (isinstance(plan,dict) and plan.get("name")==TEST_MODEL and plan.get("engine")=="magnitude"
            and plan.get("kind")=="estimate" and plan.get("sha256")==CATALOG[TEST_MODEL]["sha256"]
            and plan.get("device")=="cpu" and plan.get("workload")==dict(
                context=context,concurrency=slots,prefill=256,reserve=1<<30)
            and type(plan.get("kv")) is int and plan["kv"]==expected(context,slots))


def observe(transcript,context,slots):
    wanted=command(context,slots)
    finished=False
    actions=[]
    final=None
    reply_index=None
    for line in transcript.splitlines():
        event=strict_json(line)
        kind=event["type"]
        require(not finished and kind not in ("turn.failed","error"),"unverified CLI events")
        if kind=="turn.completed":
            finished=True
        if kind!="item.completed":
            continue
        item=event["item"]
        if item["type"]=="agent_message":
            final=item["text"].strip()
            reply_index=len(actions)
        if item["type"]=="command_execution":
            real=simple_commands(item.get("command"))==[wanted]
            success=type(item.get("exit_code")) is int and item["exit_code"]==0
            try:
                obj=strict_json(item.get("aggregated_output",""))
            except (TypeError,ValueError,RecursionError):
                obj=None
            good=matches_plan(obj,context,slots)
            # Retain only public, matched arguments and projected numeric evidence.
            actions.append(dict(command_sha256=identity(wanted) if real else None,
                                success=success,observed_kv=obj["kv"] if good else None))
    return dict(finished=finished,actions=actions,final_after=reply_index,
                reply_sha256=sha(final) if final else None)


def files(folder):
    return {p.relative_to(folder).as_posix():digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def prepare(folder):
    source=private_dir(folder/"reflow")
    for p in (ROOT/"reflow").glob("*.py"):
        require(p.is_file() and not p.is_symlink(),"invalid source")
        shutil.copyfile(p,source/p.name)
    Library(private_dir(folder/"state")).path(TEST_MODEL)
    return files(folder)


def credit(result,counters,context,slots):
    return bool("error" not in result and type(result.get("exit")) is int and result["exit"]==0 and result["finished"] is True
                and result["actions"]==[dict(command_sha256=identity(command(context,slots)),
                                             success=True,observed_kv=expected(context,slots))]
                and type(result["final_after"]) is int and result["final_after"]==1
                and result["actions"][0]["success"] is True and result["reply_sha256"]==sha(str(expected(context,slots)))
                and counters["responses_completed"]==counters["responses_started"]>=2
                and not counters["rejected"] and not counters["cancelled"])


def attempt(home,binary,profile,port,folder,context,slots):
    key=token(home)
    before=status_at(port,key)
    require(before["worker_sha256"]==digest(BINS[-1]) and before["sha256"]==WEIGHTS and
            before["model"]==MODEL and before["device"]=="cpu" and isolation(),"unexpected service")
    agent.setup(profile,MODEL,port)
    with os.fdopen(os.open(profile/"server.key",os.O_WRONLY|os.O_EXCL|os.O_CREAT,0o600),"w") as f:
        f.write(key+"\n")
    try:
        cmd,env=agent.command(profile,question(context,slots),binary,json_events=True)
        env.update(HOME=str(profile),USERPROFILE=str(profile),TMPDIR=str(private_dir(profile/"tmp")))
        process=subprocess.run(cmd,cwd=folder,env=env,capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=240)
        result=dict(observe(process.stdout,context,slots),exit=process.returncode)
    except (ValueError,KeyError,TypeError,OSError,subprocess.TimeoutExpired) as exc:
        result=dict(error=type(exc).__name__)
    finally:
        agent.undo(profile)
    after=status_at(port,key)
    stable=all(before[k]==after[k] for k in ("worker_sha256","sha256","model","session"))
    counts={k:after["counters"][k]-before["counters"][k] for k in
            ("responses_started","responses_completed","rejected","cancelled")}
    return result,counts,stable


def run(home,binary,path):
    require(isolation() and os.geteuid()!=0 and digest(binary)==CODEX and digest(BINS[-1])==WORKER and
            Library(home).load(MODEL)["sha256"]==WEIGHTS,"disconnected verified inputs required")
    with tempfile.TemporaryDirectory(dir=home) as name, path.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        root=Path(name)
        folder=private_dir(root/"checkout")
        original=prepare(folder)
        cfg=dict(model=MODEL,worker=digest(BINS[-1]),codex=CODEX,weights=WEIGHTS,device="cpu",
                 revision=os.environ["REFLOW_REVISION"],files=original,hardware=cpu_name(),cpus=os.cpu_count(),
                 network="Linux loopback only",context=32768,slots=1,prefill=256,requests=list(SLOTS),
                 budgets=list(BUDGET),rss_limit=6<<30,host_ms=50,max_gap_s=.25)
        emit(dict(configuration=cfg,id=identity(cfg)))
        with server(home,MODEL,"product",32768,1,tuning=2) as (port,_,pid,startup):
            emit(dict(ready_s=startup))
            contexts=secrets.SystemRandom().sample(range(1024,8193),3)
            emit(dict(draw=contexts))
            for i,(context,slots) in enumerate(zip(contexts,SLOTS)):
                profile=private_dir(root/f"profile-{i}")
                require(files(folder)==original,"source changed")
                start=time.perf_counter()
                with TreeRSS(os.getpid()) as tree,Pulse() as timer:
                    tree.worker=pid
                    result,counters,stable=attempt(home,binary,profile,port,folder,context,slots)
                reading=dict(tree.coverage(),elapsed_s=time.perf_counter()-start,host_ms=distribution(timer.delay),
                             peak_rss=max((n for _,n in tree.values),default=0))
                require(files(folder)==original and isolation() and stable and digest(binary)==CODEX,
                        "source, worker or environment changed")
                emit(dict(attempt=i,context=context,slots=slots,question_hash=sha(question(context,slots)),
                          verified=True,result=result,counters=counters,reading=reading))
        emit(dict(verified_end=files(folder)==original and digest(binary)==CODEX and
                  Library(home).load(MODEL)["sha256"]==WEIGHTS and digest(BINS[-1])==cfg["worker"] and isolation()))


PUBLISHED={
    "859dc08bb650f3d0fefe077ef7372000f845a7c8":"5c272501a24ba69df39e20d0fdc4b7ea27a3b5413b07f80770a154445838181b",
    "7dcebb3b68362e91ce4e5ec03be00fe43da1375d":"a4426c6f764e295ec5f974b45d0a6972fa99f801baa68ff3c70c9755b325dd5b",
}


def git_manifest(revision):
    """Bind every direct Python source in the task to a locally available commit."""
    require(re.fullmatch("[0-9a-f]{40}",revision),"unexpected revision")
    def git(*args):
        return subprocess.check_output(["git","--no-replace-objects",*args],cwd=ROOT,
                   env=dict(os.environ,GIT_NO_LAZY_FETCH="1",GIT_TERMINAL_PROMPT="0"))
    names=git("ls-tree","--name-only","-z",revision+":reflow").decode().split("\x00")
    return {"reflow/"+n:hashlib.sha256(git("show",revision+":reflow/"+n)).hexdigest()
            for n in names if n.endswith(".py")}


def source_matches(cfg):
    commit=cfg["revision"]
    if commit in PUBLISHED:
        return identity(cfg["files"])==PUBLISHED[commit]
    return git_manifest(commit)==cfg["files"]


def require_live_success(report):
    if report["credits"]!=len(SLOTS):
        raise SystemExit("one or more planner tasks did not qualify within budget")


def review(data):
    require(len(data)==7 and data[-1]=={"verified_end":True},"incomplete project check")
    cfg=data[0]["configuration"]
    require(data[0]["id"]==identity(cfg) and cfg["codex"]==CODEX and cfg["weights"]==WEIGHTS
            and cfg["network"]=="Linux loopback only" and cfg["device"]=="cpu" and cfg["model"]==MODEL
            and cfg["requests"]==list(SLOTS) and cfg["budgets"]==list(BUDGET) and
            [cfg[k] for k in ("context","slots","prefill","rss_limit","host_ms","max_gap_s")]==
            [32768,1,256,6<<30,50,.25] and data[1]["ready_s"]>0,"changed project experiment")
    require(re.fullmatch("[0-9a-f]{40}",cfg["revision"]) and cfg["worker"]==WORKER
            and cfg["hardware"]!="unknown" and type(cfg["cpus"]) is int and cfg["cpus"]>0
            and "reflow/plan.py" in cfg["files"] and "reflow/__main__.py" in cfg["files"] and
            all(re.fullmatch(r"reflow/[a-z_]+[.]py",f) and re.fullmatch("[a-f0-9]{64}",v)
                for f,v in cfg["files"].items()),"worker or source provenance missing")
    require(source_matches(cfg),"incomplete or changed source manifest")
    contexts=data[2]["draw"]
    require(len(contexts)==len(set(contexts))==3,"expected distinct contexts")
    results=[]
    for i,(slots,t) in enumerate(zip(SLOTS,data[3:-1],strict=True)):
        context=contexts[i]
        require(1024<=context<=8192,"original draw out of range")
        expected(context,slots)
        require(t["attempt"]==i and (t["slots"],t["context"])==(slots,context) and t["verified"] is True
                and t["question_hash"]==sha(question(context,slots)) and t["reading"]["elapsed_s"]>0,
                "unmatched measurement")
        counts=t["counters"]
        require(set(counts)=={"responses_started","responses_completed","rejected","cancelled"} and
                all(type(v) is int and v>=0 for v in counts.values()) and
                counts["responses_completed"]<=counts["responses_started"],"invalid request counts")
        result=t["result"]
        ok=credit(result,counts,context,slots)
        eligible=valid(t["reading"])
        elapsed=t["reading"]["elapsed_s"]
        results.append(dict(context=context,slots=slots,expected_kv=expected(context,slots),correct=ok,
                            elapsed_s=elapsed,eligible=eligible,credit=int(ok and eligible and elapsed<=BUDGET[i]),
                            error=result.get("error"),**counts))
    return dict(rows=results,correct=sum(r["correct"] for r in results),credits=sum(r["credit"] for r in results),
                serving_gain=False,gpu_measured=False)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("file",type=Path)
    p.add_argument("--home",type=Path)
    p.add_argument("--codex",type=Path)
    args=p.parse_args()
    if args.home or args.codex:
        require(args.home and args.codex,"supply both paths")
        run(args.home.resolve(),args.codex.resolve(),args.file)
    report=review(list(map(strict_json,args.file.read_bytes().splitlines())))
    print(json.dumps(report,indent=2,sort_keys=True))
    if args.home:
        require_live_success(report)
