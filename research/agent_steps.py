"""Compare two prefill caps on the same disconnected planner tasks."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import tempfile
import time

from reflow.client import status_at, strict_json
from reflow.models import Library, digest, private_dir
from reflow.protocols import require
from tools.installed import interruption_checks
from tools.live import cpu_name, server
from tools.release import verify_integrity
from . import greedy, project_check as project
from .frozen import copy_snapshot, snapshot
from .measure import Pulse, distribution, identity, paired_interval
from .repeat_calls import covered, exact_interval
from .sampling import valid

BASELINE = "859dc08bb650f3d0fefe077ef7372000f845a7c8"
STEPS = (256, 512)
ROUNDS = 6
TOTAL = len(STEPS) * len(project.SLOTS) * ROUNDS
EARLIER = ((2877,1), (1331,2), (4849,4), (3757,1), (6165,2), (3477,4))
SPEC = dict(study="codex-steps", model=project.MODEL, weights=project.WEIGHTS, worker=project.WORKER,
            codex=project.CODEX, steps=list(STEPS), slots=1, context=32768, tuning_seconds=2,
            tasks=list(project.SLOTS), rounds=ROUNDS, budgets=list(project.BUDGET), offers=TOTAL,
            device="cpu", network="Linux loopback only", host_ms=50, rss_limit=6 << 30,
            max_gap_s=.25, filesystem="uncontrolled", files=project.PUBLISHED[BASELINE])


def draw(seed, panel):
    require(panel in ("a","b") and type(seed) is int and 0 <= seed < 2**63, "unknown draw")
    rng = random.Random(seed)
    side = int(panel=="b")
    seen = {c for c,_ in EARLIER}
    answers = {project.expected(c,s) for c,s in EARLIER}
    # Reserve the narrowest pool first. The 2-slot pool has at least 12
    # admissible answers per side. Taking six leaves >=7 for one slot.
    # For four slots >=6 answers exceed the two other pools' maximum.
    # This order is for allocation only. The actual requests stay 1, 2, 4.
    schedule = {}
    for slots in (2, 1, 4):
        blocks = [b for b in range(5,33)
                  if (b*slots//4)%2 == side and project.expected(256*b,slots) not in answers]
        require(len(blocks)>=ROUNDS, "insufficient fresh answers")
        for i,block in enumerate(rng.sample(blocks, ROUNDS)):
            context = rng.choice([c for c in range(256*(block-1)+1,256*block+1)
                                  if c%2 == side and c not in seen])
            seen.add(context)
            answers.add(project.expected(context,slots))
            schedule[i,slots] = dict(context=context, slots=slots, question=project.sha(project.question(context,slots)))
    return [dict(index=i, tasks=[schedule[i,x] for x in project.SLOTS],
                 order=list(STEPS[::1 if (i+side)%2==0 else -1])) for i in range(ROUNDS)]


def check_worker(port, key, step, state=None):
    if state is None:
        state=status_at(port,key)
    require(state["model"]==project.MODEL and state["worker_sha256"]==project.WORKER
            and state["sha256"]==project.WEIGHTS and state["engine"]=="magnitude" and state["device"]=="cpu"
            and state["threads"] is None and state["batch_threads"] is None and state["tuning_seconds"]==2
            and state["workload"]==dict(context=32768,concurrency=1,prefill=step,reserve=1<<30)
            and state["queue"]==8 and state["queue_order"]=="fifo" and not state["repeat_hint"],
            "unexpected service")
    return identity(state["session"])


class Window(ExitStack):
    """Watch the prompt from its offer, including any client-side setup."""
    def begin(self, pid, submitted):
        self.submitted=submitted
        self.timer=self.enter_context(Pulse())
        self.tree=project.TreeRSS(os.getpid())
        self.tree.worker=pid
        self.tree=self.enter_context(self.tree)

    def finish(self, launched, profile_at):
        self.close()
        end=time.perf_counter()
        return dict(self.tree.coverage(), submitted_s=self.submitted-launched, profile_s=profile_at-launched,
                    finished_s=end-launched, elapsed_s=end-self.submitted, wake_sum_ms=sum(self.timer.delay),
                    host_ms=distribution(self.timer.delay), peak_rss=max((v for _,v in self.tree.values),default=0))


def run(home, binary, path, panel, registration=None):
    controlled=registration is not None
    study=os.environ["EXPERIMENT"].rsplit("-",1)[0] if controlled else SPEC["study"]
    require(not controlled or study in greedy.STUDIES,"unknown controlled study")
    revision=os.environ["REFLOW_REVISION"]
    trial=int(os.environ["REFLOW_RUN"])
    cache=home/"kernels"/"cpu-auto-tune-2"
    def trusted():
        return (os.geteuid()!=0 and project.isolation() and digest(binary)==project.CODEX
                and digest(project.BINS[-1])==project.WORKER and Library(home).load(project.MODEL)["sha256"]==project.WEIGHTS)
    require(trusted() and not cache.exists() and os.environ["REFLOW_ATTEMPT"]=="1"
            and os.environ["EXPERIMENT"]==study+"-"+panel, "fresh verified job required")
    with tempfile.TemporaryDirectory(dir=home) as tmp, path.open("x",encoding="ascii",newline="\n") as file:
        root=Path(tmp)
        folder=private_dir(root/"checkout")
        original=project.prepare(folder)
        require(identity(original)==SPEC["files"],"different application copy")
        def emit(row):
            print(json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False),file=file,flush=True)
            os.fsync(file.fileno())
        def launch(step, on_ready, plan=None):
            return server(home,project.MODEL,"product",32768,1,prefill=step,tuning=2,on_ready=on_ready,greedy_plan=plan)
        def intact():
            return project.files(folder)==original and project.isolation()
        cfg=dict(SPEC, revision=revision, panel=panel, run=trial, attempt=1,
                 hardware=cpu_name(), cpus=os.cpu_count(), available=len(os.sched_getaffinity(0)))
        if controlled:
            cfg.update(study=study,registration=registration,capture_ms=time.time_ns()//1_000_000,
                       controls=greedy.CONTROLS)
            assigned=greedy.check_registration(registration,revision,panel,trial,cfg["capture_ms"],study)
        emit(dict(configuration=cfg,id=identity(cfg)))
        start=time.perf_counter()
        completed=0
        stage="prepare"
        try:
            for step in STEPS:
                mark=time.perf_counter()
                marks=[]
                with launch(step, lambda pid,when: marks.append(when-mark)) as (port,key,_,worker_s):
                    session=check_worker(port,key,step)
                    control=interruption_checks(port,key,project.MODEL)
                    verify_integrity(control)
                emit(dict(preparation=step, ready_s=marks[0], worker_s=worker_s, seconds=time.perf_counter()-mark, session_hash=session,
                          checks=control))
            master=root/"calibration"
            cache.rename(master)
            baseline=snapshot(master)
            seed=assigned if controlled else secrets.randbits(63)
            tasks=greedy.draw(seed,panel,study) if controlled else draw(seed,panel)
            emit(dict(draw=tasks,seed=seed,calibrated=baseline))
            for group in tasks:
                if controlled:
                    prompts=private_dir(root/f"templates-{group['index']}")
                for step in group["order"]:
                    plan=greedy.configure(prompts,group,step,paired=study==greedy.matched_turn.STUDY) if controlled else None
                    cursor=0
                    stage="launch"
                    tag=(group["index"],step)
                    copy_snapshot(master,cache,baseline)
                    launched=time.perf_counter()
                    with Window() as window, launch(step,window.begin,plan) as (port,key,pid,worker_s):
                        session=check_worker(port,key,step)
                        emit(dict(launch=list(tag),initial=baseline,ready_s=window.submitted-launched,
                                  worker_s=worker_s,session_hash=session))
                        for n,task in enumerate(group["tasks"]):
                            stage="task"
                            if n:
                                window.begin(pid,time.perf_counter())
                            require(intact(),"changed inputs")
                            profile_at=time.perf_counter()
                            profile=private_dir(root/f"profile-{completed}")
                            answer,counts,stable=project.attempt(home,binary,profile,port,folder,
                                                               task["context"],task["slots"])
                            reading=window.finish(launched,profile_at)
                            state=status_at(port,key)
                            verified=bool(stable and intact() and check_worker(port,key,step,state)==session)
                            extra={}
                            if controlled:
                                calls=state["sampling_calls"]
                                require(len(calls)>=cursor,"lost sampling records")
                                extra["calls"]=calls[cursor:]
                                cursor=len(calls)
                            emit(dict(task=[*tag,n],request=task,result=answer,counters=counts,
                                      verified=verified,reading=reading,**extra))
                            completed+=1
                            require(verified,"worker or source drift")
                    stage="drain"
                    emit(dict(drained=list(tag),final=snapshot(cache),wall_s=time.perf_counter()-launched))
                    cache.rename(root/f"used-{tag[0]}-{step}")
            emit(dict(verified_end=intact() and trusted() and snapshot(master)==baseline))
        except Exception as exc:
            emit(dict(stopped=stage,exception=type(exc).__name__,recorded=completed,
                      remaining=TOTAL-completed,elapsed_s=time.perf_counter()-start))
            raise


def positive(value):
    return type(value) in (float,int) and 0<value<math.inf


def plausible_timer(reading):
    """Bound total wake delay using the retained nearest ranks and the actual sum."""
    wake,seconds,delay=reading["host_ms"],reading["elapsed_s"],reading["wake_sum_ms"]
    if not (covered(wake,seconds) and type(delay) in (int,float) and 0<=delay<math.inf):
        return False
    n=wake["n"]
    ranks=[1,math.ceil(n*.5),math.ceil(n*.95),math.ceil(n*.99),n]
    values=[wake[k] for k in ("min","p50","p95","p99","max")]
    lower=upper=values[0]
    for i in range(1,len(ranks)):
        gap=ranks[i]-ranks[i-1]
        if gap:
            lower+=(gap-1)*values[i-1]+values[i]
            upper+=gap*values[i]
    # Pulse sleeps at least 50 ms between completed observations. Allow one
    # pending wake at stop, plus clock resolution and sampler bookkeeping.
    span=n*.05+delay/1000
    return lower-1e-6<=delay<=upper+1e-6 and span<=seconds+1e-6 and seconds-span<=.05+wake["max"]/1000


def task_result(row, task, n, launch, previous, controlled=False):
    require(row["verified"] is True and identity(row["request"])==identity(task),"changed planner request")
    counters=row["counters"]
    require(set(counters)=={"responses_started","responses_completed","rejected","cancelled"}
            and all(type(v) is int and v>=0 for v in counters.values())
            and counters["responses_completed"]<=counters["responses_started"],"invalid counters")
    reading=row["reading"]
    seconds=reading["elapsed_s"]
    offered,profile,end=(reading[k] for k in ("submitted_s","profile_s","finished_s"))
    require(all(positive(s) for s in (seconds,offered,profile,end)) and previous<=offered<=profile<=end
            and (n!=0 or offered==launch) and abs(end-offered-seconds)<1e-6,"invalid task clock")
    eligible=valid(reading) and plausible_timer(reading) and (not controlled or greedy.confirmed(row))
    result=row["result"]
    right=project.credit(result,counters,task["context"],task["slots"])
    finished=bool("error" not in result and type(result.get("exit")) is int and result["exit"]==0
                  and result.get("finished") is True and not counters["cancelled"] and not counters["rejected"]
                  and counters["responses_started"]==counters["responses_completed"]>0)
    cost=seconds+(launch if n==0 else 0)
    return dict(correct=right,completed=finished,eligible=eligible,credit=int(right and eligible and seconds<=project.BUDGET[n]),
                with_launch=int(right and eligible and cost<=project.BUDGET[n]),elapsed_s=seconds,
                rss=reading["peak_rss"],wake_ms=reading["host_ms"]["p99"],late=seconds>project.BUDGET[n],
                **counters)


def score(rows):
    cfg=rows[0]["configuration"]
    controlled=cfg["study"] in greedy.STUDIES
    spec=dict(SPEC,study=cfg["study"],controls=greedy.CONTROLS) if controlled else SPEC
    require(identity(cfg)==rows[0]["id"] and identity({k:cfg[k] for k in spec})==identity(spec)
            and type(cfg["attempt"]) is type(cfg["run"]) is int and cfg["attempt"]==1 and cfg["run"]>0
            and re.fullmatch("[0-9a-f]{40}",cfg["revision"]) and cfg["panel"] in ("a","b")
            and cfg["hardware"]!="unknown" and type(cfg["cpus"]) is type(cfg["available"]) is int
            and cfg["cpus"]>=cfg["available"]>0,"unmatched planner configuration")
    if controlled:
        assigned=greedy.check_registration(cfg["registration"],cfg["revision"],cfg["panel"],cfg["run"],cfg["capture_ms"],cfg["study"])
    if "stopped" in rows[-1]:
        count=sum("task" in r for r in rows[1:-1])
        require(count==rows[-1]["recorded"]==TOTAL-rows[-1]["remaining"] and 0<=count<=TOTAL
                and positive(rows[-1]["elapsed_s"]),"incorrect incomplete count")
        return dict(stopped=rows[-1],offers=TOTAL,qualified=False,serving_gain=False,gpu_measured=False)
    require(len(rows)==5+ROUNDS*10 and rows[-1]["verified_end"] is True,"incomplete comparison")
    sessions=set()
    def session(item):
        value=item["session_hash"]
        require(re.fullmatch("[a-f0-9]{64}",value) and value not in sessions and positive(item["ready_s"])
                and positive(item["worker_s"]) and item["worker_s"]<=item["ready_s"],
                "missing or reused worker")
        sessions.add(value)
    for step,item in zip(STEPS,rows[1:3],strict=True):
        session(item)
        require(item["preparation"]==step and positive(item["seconds"]) and item["seconds"]>=item["ready_s"],"different preparation")
        verify_integrity(item["checks"])
    refs=rows[1]["checks"]["reference"]==rows[2]["checks"]["reference"]
    seed=rows[3]["seed"]
    if controlled:
        require(seed==assigned,"unregistered draw")
    groups=greedy.draw(seed,cfg["panel"],cfg["study"]) if controlled else draw(seed,cfg["panel"])
    baseline=rows[3]["calibrated"]
    require(identity(groups)==identity(rows[3]["draw"]) and type(baseline["count"]) is type(baseline["bytes"]) is int
            and min(baseline["count"],baseline["bytes"])>0 and re.fullmatch("[a-f0-9]{64}",baseline["sha256"]),
            "changed tasks or kernel cache")
    unchanged=True
    results={step:[] for step in STEPS}
    pos=4
    for group in groups:
        for step in group["order"]:
            header,*records,end=rows[pos:pos+5]
            pos+=5
            key=[group["index"],step]
            session(header)
            require(header["launch"]==end["drained"]==key and header["initial"]==baseline,
                    "worker order or initial cache mismatch")
            attempts=[]
            previous=header["ready_s"]
            for n,(row,task) in enumerate(zip(records,group["tasks"],strict=True)):
                require(row["task"]==key+[n],"unpaired planner task")
                attempts.append(task_result(row,task,n,header["ready_s"],previous,controlled))
                previous=row["reading"]["finished_s"]
            require(positive(end["wall_s"]) and end["wall_s"]>=previous,"uncovered launch")
            unchanged &= end["final"]==baseline
            results[step].append(dict(tasks=attempts,ready_s=header["ready_s"],wall_s=end["wall_s"]))
    metrics={}
    for step,runs in results.items():
        vals=[x for r in runs for x in r["tasks"]]
        wall=sum(r["wall_s"] for r in runs)
        fields=("credit","completed","correct","with_launch","late","eligible","responses_started",
                "responses_completed","rejected","cancelled")
        metrics[str(step)]=dict(**{k:sum(v[k] for v in vals) for k in fields},
                         first=sum(r["tasks"][0]["credit"] for r in runs),
                         warm=sum(v["credit"] for r in runs for v in r["tasks"][1:]),
                         task_s=distribution(v["elapsed_s"] for v in vals),
                         launch_s=distribution(r["ready_s"] for r in runs),
                         peak_rss=max(v["rss"] for v in vals),wake_ms=max(v["wake_ms"] for v in vals),
                         wall_s=wall,offers_per_s=len(vals)/wall,completed_per_s=sum(v["completed"] for v in vals)/wall,
                         credited_per_s=sum(v["credit"] for v in vals)/wall)
    deltas=[]
    lost=lost_correct=gained=0
    for base,other in zip(results[256],results[512],strict=True):
        changes=[]
        for a,b in zip(base["tasks"],other["tasks"],strict=True):
            lost+=int(a["credit"] and not b["credit"])
            gained+=int(b["credit"] and not a["credit"])
            lost_correct+=int(a["correct"] and not b["correct"])
            changes.append(b["credit"]-a["credit"])
        deltas.append(sum(changes))
    ci=paired_interval(deltas)
    exact=exact_interval(deltas)
    qualified=bool(refs and unchanged and min(ci[0],exact[0])>0 and not lost and not lost_correct
                   and all(m["correct"]==m["eligible"]==18 for m in metrics.values()))
    extra={}
    if controlled:
        stream=greedy.streams(rows,metrics)
        extra["stream"]=stream
        if cfg["study"]==greedy.matched_turn.STUDY:
            gaps=greedy.matched_turn.gaps(rows,groups)
            extra["gap_sensitivity"]=gaps
            extra["turns"]=greedy.matched_turn.compare_turns(rows)
            qualified &= extra["turns"]["consistent"]
            qualified &= min(gaps["paired_95"][0],gaps["paired_97_5"][0])>0 and not gaps["lost"]
        qualified &= all(stream["matched_tasks"][k]==TOTAL//2 for k in
                         ("first_wires","first_inputs","first_usage","all_wires","all_usage"))
    return dict(panel=cfg["panel"],offers=TOTAL,hardware=cfg["hardware"],calibration_s=sum(
                x["seconds"] for x in rows[1:3]),reference_match=refs,cache_unchanged=unchanged,metrics=metrics,
                delta=deltas,lost=lost,lost_correct=lost_correct,gained=gained,paired_95=ci,paired_97_5=exact,
                qualified=qualified,serving_gain=False,gpu_measured=False,default_change=False,tuning_payback=None,**extra)


def compare(sets, *, raw, dispatch, records):
    """Recompute the decision from both ledgers and the first-dispatch receipts."""
    from hashlib import sha256
    from tools.qualification import bind_assignment
    from .receipts import ARCHIVES, verify_archived

    rev=dispatch["revision"]
    proof=records["receipts"]
    assignments=dispatch["assignments"]
    require(len(proof)==len(sets)==len(raw)==2 and records["revision"]==rev
            and set(assignments)=={"a","b"} and 0<assignments["a"]<assignments["b"]
            and re.fullmatch("[0-9a-f]{40}",records["source"])
            and type(records["review"]) is int and records["review"]>0
            and all(len({r[field] for r in proof})==2 for field in ("run","job","id")),
            "incorrect original archive receipts")
    study=sets[0][0]["configuration"]["study"]
    if study in ARCHIVES:
        verify_archived(study,rev,records)
    for panel,rows,body,obs in zip("ab",sets,raw,proof,strict=True):
        cfg=rows[0]["configuration"]
        require(cfg["study"]==study and (study not in greedy.STUDIES or cfg["registration"]["assignments"]==assignments)
                and obs["revision"]==cfg["revision"]==rev and cfg["panel"]==panel
                and obs["assignments"]==assignments and obs["run"]==assignments[panel]
                and obs["file"]==study+".jsonl" and obs["records"]==len(rows)
                and obs["outcome"] in ("success","failure")
                and all(type(obs[k]) is int and obs[k]>0 for k in ("id","job","run","bytes"))
                and re.fullmatch("sha256:[a-f0-9]{64}",obs["digest"])
                and type(body) is bytes and obs["sha256"]==sha256(body).hexdigest()
                and body==b"".join((json.dumps(r,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
                                  for r in rows), "changed job or ledger")
        bind_assignment(obs,body)
    reports=list(map(score,sets))
    complete=all("stopped" not in r for r in reports)
    same_reference=same_inventory=False
    if complete:
        tasks=[t for rows in sets for g in rows[3]["draw"] for t in g["tasks"]]
        if study in greedy.STUDIES:
            require(tasks[:TOTAL//2]==tasks[TOTAL//2:],"different panel inputs")
            tasks=tasks[:TOTAL//2]
        require(len({t["context"] for t in tasks})==len({
            project.expected(t["context"],t["slots"]) for t in tasks})==len(tasks),"overlap in fresh draws")
        same_reference=len({identity(x["checks"]["reference"]) for rows in sets for x in rows[1:3]})==1
        same_inventory=identity(sets[0][3]["calibrated"])==identity(sets[1][3]["calibrated"])
    passed=bool(complete and same_reference and same_inventory and all(r["qualified"] for r in reports)
                and all(obs["outcome"]=="success" for obs in proof))
    return dict(revision=rev,assignments=assignments,panels=reports,offers=2*TOTAL,
                both_passed=passed,same_reference=same_reference,same_inventory=same_inventory,
                serving_gain=False,
                default_change=False,gpu_measured=False,tuning_payback=None)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path",type=Path)
    parser.add_argument("--home",type=Path)
    parser.add_argument("--codex",type=Path)
    parser.add_argument("--panel",choices=["a","b"])
    parser.add_argument("--registration",type=Path)
    opts=parser.parse_args()
    if opts.home or opts.panel or opts.codex or opts.registration:
        require(opts.home and opts.panel and opts.codex,"supply both verified inputs and a panel")
        run(opts.home.resolve(),opts.codex.resolve(),opts.path,opts.panel,
            strict_json(opts.registration.read_bytes()) if opts.registration else None)
    report=score(list(map(strict_json,opts.path.read_bytes().splitlines())))
    print(json.dumps(report,sort_keys=True,indent=2,allow_nan=False))
