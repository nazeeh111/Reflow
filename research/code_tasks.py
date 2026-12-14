"""Fresh read-only coding tasks. Never execute or store generated answers."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import platform
import random
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time

from reflow import agent
from reflow.client import status_at, strict_json
from reflow.models import Library, digest, private_dir, token
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .codex_pairs import (BINS, BUDGET, CODEX, ENGINE_SHA, MAX_DELAY, MAX_SAMPLE_GAP, MEMORY,
                          MODEL, MODES, QUALITY, SETTINGS, WEIGHTS, FrozenStart, completion, limits,
                          run_trial, sha)
from .frozen import copy_snapshot, snapshot
from .measure import distribution, identity, paired_interval
from .protocols import require

ROUNDS = 8
QUESTION = ("Use local tools to read limits.py and run python3 -B check.py in this folder. "
            "One comparison has an equality-boundary bug. Do not edit files. "
            "Reply only with ticket/function/operator using the ticket value, the failing function "
            "name and the corrected operator (<, <=, > or >=). No spaces or formatting.")
FORMAT = ("Write the 12 characters after ticket=, then a slash, the name alone, another slash "
          "and just the replacement symbol. Stop there. Four unrelated examples of the format "
          "are 0123456789ab/alpha/< 0123456789ab/beta/<= 0123456789ab/gamma/> "
          "0123456789ab/delta/>=. Use your actual ticket, function and symbol.")
OPS = ("<","<=",">",">=")
NAMES = ("fits","allowed","eligible","accepts","available","within_limit","sufficient","can_start")
SPEC = dict(model=MODEL,weights=WEIGHTS,codex=CODEX,engine=ENGINE_SHA,question_sha256=sha(QUESTION),
            settings=SETTINGS,network="Linux loopback only",rounds=ROUNDS,context=32768,slots=1,
            prefill=256,budgets=BUDGET,max_gap_s=MAX_SAMPLE_GAP,host_limit_ms=MAX_DELAY,
            rss_limit=MEMORY,device="cpu",vram=None,kernel_search_s=2,filesystem="uncontrolled")


def order(index,modes=MODES):
    return modes if (index+index//4)%2==0 else modes[::-1]


def generate(index, seed):
    """Return trusted source strings, discriminating observations and exact answer."""
    require(type(index) is int and 0<=index<ROUNDS and type(seed) is int and 0<=seed<2**63,
            "invalid draw")
    rng=random.Random(seed)
    ticket=f"{rng.getrandbits(48):012x}"
    names=rng.sample(NAMES,3)
    bounds=rng.sample(range(12,99),3)
    target=rng.randrange(3)
    functions=[]
    expected=[]
    for i,(name,n) in enumerate(zip(names,bounds)):
        op=index%4 if i==target else rng.randrange(4)
        # Expected values are defined independently of the generated comparison.
        truth=((True,False,False),(True,True,False),(False,False,True),(False,True,True))[op]
        wrong=op^int(i==target)
        functions.append(f"def {name}(value):\n    return value {OPS[wrong]} {n}\n")
        expected.extend((name,n+offset,want) for offset,want in zip((-1,0,1),truth))
        if i==target:
            broken=functions[-1].replace("    ","").strip().splitlines()
            mismatch=f"FAIL {name}({n}) expected {truth[1]} got {not truth[1]}"
            answer=f"{ticket}/{name}/{OPS[op]}"
            corrected=functions[-1].replace(f" {OPS[wrong]} ",f" {OPS[op]} ")
    script=("import limits\n"+f"print('ticket={ticket}')\n"+
            f"for name, n, expected in {expected!r}:\n"
            "    got = getattr(limits, name)(n)\n"
            "    if got != expected:\n"
            "        print(f'FAIL {name}({n}) expected {expected} got {got}')\n")
    files={"limits.py":"\n".join(functions),"check.py":script}
    functions[target]=corrected
    return files,"\n".join(functions),broken,[f"ticket={ticket}",mismatch],answer


def unchanged(root,files):
    return (set(p.name for p in root.iterdir())==set(files) and all(
        not (root/name).is_symlink() and (root/name).is_file()
        and (root/name).read_bytes()==body.encode() for name,body in files.items()))


def prepare(root,index,seed):
    files,corrected,_,lines,_=generate(index,seed)
    # Only run the generator's own code. Never take a file path or a program
    # from an agent. -S keeps site packages out of the fixture.
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder=Path(tmp)
        for name,body in files.items():
            (folder/name).write_bytes(body.encode())
        for source,expected in ((files["limits.py"],lines),(corrected,lines[:1])):
            (folder/"limits.py").write_bytes(source.encode())
            result=subprocess.check_output([sys.executable,"-B","-S","check.py"],cwd=folder,
                                           text=True,timeout=30,env={})
            require(result.splitlines()==expected,"fixture does not isolate the intended bug")
    for name,body in files.items():
        with (root/name).open("xb") as f:
            f.write(body.encode())
    require(unchanged(root,files),"unexpected fixture contents")
    return identity(files)


def simple_commands(text):
    """Recognize complete argv groups without executing shell or agent output."""
    if not isinstance(text,str) or len(text)>16384:
        return []
    try:
        outer=shlex.split(text)
        if len(outer)==3 and outer[1] in ("-c","-lc") and outer[0] in (
                "sh","bash","zsh","/bin/sh","/bin/bash","/bin/zsh","/usr/bin/bash"):
            text=outer[2]
        # Reject comments, expansion, pipelines, redirections and compound
        # grammar. Only simple sequential or all-success chains are evidence.
        if any(c in text for c in "#$`|()<>\\") or re.search(r"(?<!&)&(?!&)",text):
            return []
        if "&&" in text and (";" in text or "\n" in text.strip()):
            return []
        pieces=re.split(r"&&|;|\n",text.strip())
        groups=[shlex.split(p) for p in pieces if p.strip()]
        if not groups or any(not g or g[0] in (
                "if","then","fi","for","do","done","while","until","case","esac","exit","return","exec","!") for g in groups):
            return []
        return groups
    except ValueError:
        return []


def saw_reproducer(groups):
    return any(len(argv)==3 and argv[0] in ("python3","/usr/bin/python3","/usr/local/bin/python3")
               and argv[1]=="-B" and argv[2] in ("check.py","./check.py") for argv in groups)


def saw_source(groups):
    return any(argv[0].split("/")[-1] in ("cat","sed","head","tail","rg","grep","nl","awk","bat")
               and any(arg in ("limits.py","./limits.py") for arg in argv[1:]) for argv in groups)


def observed_turn(transcript,index,seed):
    _,_,broken,expected,answer=generate(index,seed)
    final=""
    final_after=0
    completed=False
    observations=[]
    for raw in transcript.splitlines():
        event=strict_json(raw)
        require(not completed and event.get("type") not in ("error","turn.failed"),"failed or trailing event")
        if event.get("type")=="turn.completed":
            completed=True
        if event.get("type")!="item.completed":
            continue
        item=event["item"]
        if item["type"]=="agent_message":
            final=item["text"].strip()
            final_after=len(observations)
        if item["type"]=="command_execution":
            cmd=item.get("command") or ""
            out=item.get("aggregated_output") or ""
            passed=type(item.get("exit_code")) is int and item["exit_code"]==0
            groups=simple_commands(cmd)
            read=bool(saw_source(groups) and all(e in out for e in broken))
            ran=bool(saw_reproducer(groups) and all(e in out.splitlines() for e in expected))
            observations.append(dict(ok=passed,read=read,reproduced=ran))
    return answer,final,dict(commands=observations,final_after=final_after,turn_completed=completed,
                             command_check="simple-argv-v2")


def evidence(transcript,index,seed):
    answer,final,turn=observed_turn(transcript,index,seed)
    ticket,name,op=answer.split("/")
    return dict(expected_sha256=sha(answer),actual_sha256=sha(final),**turn,ticket_present=ticket in final,
                function_present=name in final,operator_suffix=final.endswith("/"+op),
                full_answer_present=answer in final,single_line=len(final.splitlines())==1,
                expected_prefix=final.startswith(ticket+"/"+name+"/"))


def correct(task):
    commands=task.get("commands",[])
    return bool(type(task.get("exit")) is int and task["exit"]==0 and task["expected_sha256"]==task["actual_sha256"]
                and task["turn_completed"] is True and task["final_after"]==len(commands)
                and task["unchanged"] and task["session_stable"] and task["isolated"]
                and any(x["ok"] and x["read"] for x in commands)
                and any(x["ok"] and x["reproduced"] for x in commands))


def exercise(home,name,port,binary,root,timeout,*,trusted_sha256,fixed_case,client_home,ticket_only,
             question=QUESTION,schema=None,parse=evidence):
    folder,index,seed=fixed_case
    files=generate(index,seed)[0]
    require(unchanged(folder,files) and isolation() and digest(binary)==trusted_sha256==CODEX,
            "untrusted setup")
    key=token(client_home)
    before=status_at(port,key)
    require(before["model"]==name==MODEL and before["sha256"]==Library(home).load(name)["sha256"]==WEIGHTS
            and before["session"] and before["worker_sha256"],"unverified worker")
    with tempfile.TemporaryDirectory(dir=root) as loc:
        profile=private_dir(Path(loc)/"profile")
        agent.setup(profile,name,port)
        # Never depend on the runner's umask for the temporary client secret.
        flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL
        with os.fdopen(os.open(profile/"server.key",flags,0o600),"wb") as f:
            f.write((key+"\n").encode())
        try:
            args,env=agent.command(profile,question,binary,json_events=True)
            if schema is not None:
                contract=Path(loc)/"answer-schema.json"
                contract.write_text(json.dumps(schema),encoding="ascii")
                require(args[-2:]==["--",question],"unexpected command layout")
                args[-2:-2]=["--output-schema",str(contract)]
            env.update(HOME=loc,USERPROFILE=loc,TMPDIR=str(private_dir(Path(loc)/"tmp")))
            try:
                result=subprocess.run(args,cwd=folder,env=env,stdin=subprocess.DEVNULL,
                                      capture_output=True,text=True,timeout=timeout)
                output,status=result.stdout,result.returncode
            except subprocess.TimeoutExpired:
                output,status="","timeout"
        finally:
            agent.undo(profile)
    after=status_at(port,key)
    same=all(before[k]==after[k] for k in ("model","worker_sha256","session","sha256"))
    counts={k:after["counters"][k]-before["counters"][k] for k in ("responses_started","responses_completed")}
    try:
        events=parse(output,index,seed)
    except (ValueError,KeyError,TypeError,AttributeError):
        # Retain the rejected offer without disclosing stderr or command output.
        return dict(correct=False,error="InvalidCodexEvents")
    data=dict(**events,**counts,exit=status,input_sha256=identity(files),
              worker_sha256=before["worker_sha256"],unchanged=unchanged(folder,files),session_stable=same,
              isolated=isolation() and digest(binary)==CODEX)
    return dict(**data,correct=correct(data))


def experiment(home,binary,path,*,examples=False):
    modes=QUALITY if examples else MODES
    settings=dict(SPEC,examples_sha256=sha(FORMAT)) if examples else SPEC
    run_pairs(home,binary,path,modes,settings,lambda:FrozenStart(QUESTION,instruction=FORMAT),
              lambda mode,first:exercise)


def run_pairs(home,binary,path,modes,settings,first_request,exercise_for):
    """Share the job lifecycle, input draw, paired order and worker checks."""
    compare_workers=modes==MODES
    require(isolation() and digest(binary)==CODEX and Library(home).load(MODEL)["sha256"]==WEIGHTS,
            "unverified job setup")
    root=home/"diagnosis"
    root.mkdir(mode=0o700)
    client=private_dir(root/"client")
    cache=private_dir(root/"snapshot")
    def workers():
        return {m:digest(b if compare_workers else BINS[-1]) for m,b in zip(modes,BINS,strict=True)}
    cfg=dict(settings,revision=os.environ["REFLOW_REVISION"],hardware=cpu_name(),cpu_count=os.cpu_count(),
             kernel=platform.release(),binaries=workers())
    with path.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        emit(dict(configuration=cfg,id=identity(cfg)))
        start=time.monotonic()
        with server(home,MODEL,"stock" if compare_workers else "reflow",32768,1,tuning=2,exact_cache=cache):
            pass
        original=snapshot(cache)
        emit(dict(calibrated=original,seconds=time.monotonic()-start))
        for i in range(ROUNDS):
            seed=secrets.randbits(63)
            directory=private_dir(root/f"task-{i}")
            source=prepare(directory,i,seed)
            emit(dict(code_draw=i,seed=seed,input_sha256=source))
            frozen=first_request()
            for mode in order(i,modes):
                kernels=copy_snapshot(cache,root/f"cache-{i}-{mode}",original)
                record=asyncio.run(run_trial(home,binary,client,(directory,i,seed),kernels,i,mode,
                                              cfg["binaries"][mode],frozen,exercise_fn=exercise_for(mode,frozen)))
                emit(dict(**record,initial_cache=original))
                print("Round",i,mode,[r["credit"] for r in record["rows"]],flush=True)
        emit(dict(verified_end=(isolation() and digest(binary)==CODEX and snapshot(cache)==original and
                                 workers()==cfg["binaries"]
                                 and Library(home).load(MODEL)["sha256"]==WEIGHTS)))


def summarize(rows):
    calls=[event for r in rows for event in r["calls"]]
    answers=[r["result"] for r in rows]
    good_commands=[[cmd for cmd in a.get("commands",[]) if cmd["ok"]] for a in answers]
    measured=[r["reading"] for r in rows if r.get("reading")]
    return dict(arrivals=len(rows),correct=sum(r["correct"] for r in rows),
                credits=sum(r["credit"] for r in rows),
                late=sum(r["elapsed"] is not None and r["elapsed"]>r["budget"] for r in rows),
                eligible=sum(r["eligible"] for r in rows),
                harness_errors=sum("error" in a for a in answers),
                unavailable=sum(not r["calls"] for r in rows),
                with_output=sum(any(q.get("status")==200 and q.get("outputs",0)>0
                                    for q in r["calls"]) for r in rows),
                reads=sum(any(c["read"] for c in task) for task in good_commands),
                reproductions=sum(any(c["reproduced"] for c in task) for task in good_commands),
                returned_ticket=sum(a.get("ticket_present",False) for a in answers),
                returned_function=sum(a.get("function_present",False) for a in answers),
                operator_suffix=sum(a.get("operator_suffix",False) for a in answers),
                exact_replies=sum(bool(a.get("actual_sha256")) and a["expected_sha256"]==a["actual_sha256"]
                                  for a in answers),
                api_calls=len(calls),rejected_calls=sum(q.get("status")==429 for q in calls),
                failed_calls=sum(q.get("status")!=200 or not q.get("outputs") for q in calls),
                queue_ms=distribution(q.get("queue_ms") for q in calls),
                first_delta_ms=distribution(q.get("first_ms") for q in calls),
                task_s=distribution(r["elapsed"] for r in rows),
                tokens_per_s=distribution(sum(q["outputs"] for q in r["calls"])/r["elapsed"]
                    for r in rows if r["elapsed"] and r["calls"]
                    and all(q.get("outputs") for q in r["calls"])),
                peak_rss=distribution(v.get("rss") for v in measured),
                wake_ms=distribution(v["host"]["p99"] for v in measured))


def review(records):
    require(len(records)==3+3*ROUNDS and records[-1]=={"verified_end":True},"unverified study")
    cfg=records[0]["configuration"]
    examples="examples_sha256" in cfg
    modes=QUALITY if examples else MODES
    require(not examples or cfg["examples_sha256"]==sha(FORMAT),"different examples")
    require(records[0]["id"]==identity(cfg) and all(cfg[k]==v for k,v in SPEC.items())
            and re.fullmatch("[0-9a-f]{40}",cfg["revision"])
            and set(cfg["binaries"])==set(modes) and len(set(cfg["binaries"].values()))==(1 if examples else 2)
            and all(re.fullmatch("[0-9a-f]{64}",v) for v in cfg["binaries"].values())
            and cfg["hardware"]!="unknown" and cfg["cpu_count"]>=1,"settings drift")
    initial=records[1]["calibrated"]
    require(initial["count"]>0 and initial["bytes"]>0 and re.fullmatch("[0-9a-f]{64}",initial["sha256"])
            and records[1]["seconds"]>0,"missing shared preparation")
    grouped={m:{p:[] for p in BUDGET} for m in modes}
    seen=set()
    for i in range(ROUNDS):
        draw=records[2+3*i]
        files,_,_,_,answer=generate(i,draw["seed"])
        require(draw["code_draw"]==i and draw["input_sha256"]==identity(files)
                and identity(files) not in seen,"changed or repeated fixture")
        seen.add(identity(files))
        observed=set()
        by_arm={m:set() for m in modes}
        for j,mode in enumerate(order(i,modes)):
            trial=records[3+3*i+j]
            require(trial["run"]==mode and trial["index"]==i and trial["initial_cache"]==initial and
                    [r["phase"] for r in trial["rows"]]==list(BUDGET),"unmatched trial")
            for row in trial["rows"]:
                phase,task,queries=row["phase"],row["result"],row["calls"]
                require(row["budget"]==BUDGET[phase],"changed deadline")
                if queries:
                    observed.add(queries[0]["before_instruction" if examples else "wire_sha256"])
                    by_arm[mode].add(queries[0]["wire_sha256"])
                for q in queries:
                    if examples:
                        require(all(re.fullmatch("[0-9a-f]{64}",q[k]) for k in ("request","before_instruction"))
                                and (q["request"]!=q["before_instruction"])==(mode=="checked"),
                                "instruction applied to the wrong arm")
                    require(re.fullmatch("[0-9a-f]{64}",q["wire_sha256"]) and q["elapsed_ms"]>0
                            and ("hits" not in q or 0<=q["hits"]<=q["inputs"]),"invalid gateway record")
                if "error" in task:
                    require(set(task)=={"error","correct"} and task["correct"] is False,"ambiguous failure")
                else:
                    require(task["input_sha256"]==identity(files) and task["expected_sha256"]==sha(answer)
                            and task["worker_sha256"]==cfg["binaries"][mode]
                            and re.fullmatch("[0-9a-f]{64}",task["actual_sha256"])
                            and (task["expected_sha256"]!=task["actual_sha256"]
                                 or task["ticket_present"] and task["function_present"] and task["operator_suffix"])
                            and all(all(type(c[k]) is bool for k in ("ok","read","reproduced"))
                                    for c in task["commands"]),"wrong case, worker or evidence")
                if examples and "error" not in task:
                    require(all(type(task[k]) is bool for k in ("full_answer_present","single_line","expected_prefix"))
                            and (task["expected_sha256"]!=task["actual_sha256"] or
                                 task["full_answer_present"] and task["single_line"] and task["expected_prefix"]),
                            "inconsistent answer flags")
                require(task["correct"]==correct(task),"invalid answer grade")
                valid=bool(row.get("reading") and limits(row["reading"]))
                passed=completion(task,queries)
                elapsed=row["elapsed"]
                require((elapsed is not None and elapsed>0) or (
                        trial["failure"] and not valid and not queries and not passed),"missing phase")
                require(row["eligible"]==valid and row["correct"]==passed
                        and row["credit"]==int(valid and passed and elapsed<=row["budget"]),"bad credit")
                grouped[mode][phase].append(row)
        require(len(observed)<=1,"changed initial wire requests")
        if examples:
            require(all(len(v)<=1 for v in by_arm.values()) and by_arm["plain"].isdisjoint(by_arm["checked"]),
                    "unexpected first request after adding examples")
    results={}
    for phase in BUDGET:
        control,trial=[grouped[m][phase] for m in modes]
        pairs=list(zip(control,trial,strict=True))
        delta=[r["credit"]-s["credit"] for s,r in pairs]
        def equal(field,first=False):
            comparable=[(s["calls"],r["calls"]) for s,r in pairs if s["calls"] and r["calls"]]
            def values(calls):
                return [c.get(field) for c in (calls[:1] if first else calls)]
            observed=[(values(a),values(b)) for a,b in comparable if None not in values(a)+values(b)]
            return dict(pairs=len(observed),same=sum(a==b for a,b in observed))
        left,right=summarize(control),summarize(trial)
        first=equal("before_instruction" if examples else "wire_sha256",True)
        available=(first["same"]==ROUNDS and all(arm["with_output"] and not arm["harness_errors"]
                                                 for arm in (left,right)))
        results[phase]=dict(zip(modes,(left,right)),delta=delta,comparison_available=available,
                            paired_95=paired_interval(delta) if available else None,first_wire=equal("wire_sha256",True),
                            all_wire=equal("wire_sha256"),same_hits=equal("hits"),
                            gained=sum(d>0 for d in delta),lost=sum(d<0 for d in delta),
                            lost_correct=sum(s["correct"] and not r["correct"] for s,r in pairs))
        if examples:
            results[phase]["first_before_examples"]=first
            for mode in modes:
                for field in ("full_answer_present","single_line","expected_prefix"):
                    results[phase][mode][field]=sum(r["result"].get(field,False) for r in grouped[mode][phase])
    return dict(revision=cfg["revision"],hardware=cfg["hardware"],calibration_s=records[1]["seconds"],
                phases=results,comparison_available=all(v["comparison_available"] for v in results.values()),
                serving_gain=False,measured_payback=None,measured_vram=None)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--home",type=Path)
    parser.add_argument("--codex",type=Path)
    parser.add_argument("--examples",action="store_true",help="new paired prompt study on one worker")
    options=parser.parse_args()
    if options.examples and not options.home:
        parser.error("--examples requires a new live study")
    if options.home or options.codex:
        if not (options.home and options.codex):
            parser.error("provide both --codex and --home for a new experiment")
        experiment(options.home.resolve(strict=True),options.codex.resolve(strict=True),options.output,
                   examples=options.examples)
    report=review(list(map(json.loads,options.output.read_bytes().splitlines())))
    print(json.dumps(report,indent=2,sort_keys=True))
    if options.home and not report["comparison_available"]:
        sys.exit("No valid comparison. Check harness errors, missing calls and worker outputs.")
