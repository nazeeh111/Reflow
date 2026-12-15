"""Benchmark-only rendering of one observed planner result for stateless Responses."""
from __future__ import annotations

import json
import random
import re

from reflow.client import strict_json
from reflow.protocols import require
from . import project_check as project
from .measure import identity

STUDY="codex-matched"
HEADER=re.compile(r"(?:Chunk ID: [^\r\n]{1,96}\n)?Wall time: \d+(?:\.\d+)? seconds\n"
                  r"Process exited with code 0\n(?:Original token count: \d+\n)?Output:\n")


def draw(seed,panel):
    from .agent_steps import ROUNDS, STEPS
    rng=random.Random(seed)
    # All prior questions had <=32 blocks. Above 64, an old rounded
    # answer has to be a multiple of four. These three bands are disjoint.
    blocks=rng.sample([b for b in range(65,113) if b%4],ROUNDS*3)
    groups=[]
    for i in range(ROUNDS):
        tasks=[]
        for slots in project.SLOTS:
            b=blocks.pop()
            c=rng.randrange((b-1)*256+1,b*256+1)
            tasks.append(dict(context=c,slots=slots,question=project.sha(project.question(c,slots))))
        groups.append(dict(index=i,tasks=tasks,order=list(STEPS[::1 if (i+int(panel=="b"))%2==0 else -1])))
    return groups


def project_result(output,command):
    """Only copy a successful command's own fields. Never compute the answer here."""
    if isinstance(output,list):
        require(len(output)==1 and output[0]["type"]=="input_text","unexpected tool content")
        text=output[0]["text"]
    else:
        text=output
    header=HEADER.match(text)
    require(header is not None,"incomplete execution")
    obj=strict_json(text[header.end():])
    work=obj["workload"]
    require(command==" ".join(project.command(work["context"],work["concurrency"]))
            and obj["name"]==project.TEST_MODEL and obj["kind"]=="estimate" and obj["device"]=="cpu"
            and obj["engine"]=="magnitude" and obj["sha256"]==project.CATALOG[project.TEST_MODEL]["sha256"]
            and type(obj["kv"]) is int and obj["kv"]>=0,"unexpected plan")
    for key in ("disk_available","disk_margin"):
        del obj[key]
    projected="Process exited with code 0\nOutput:\n"+json.dumps(obj,indent=2,allow_nan=False)+"\n"
    if isinstance(output,list):
        projected=[dict(output[0],text=projected)]
    return projected,dict(raw_result=identity(output),result=identity(projected),observed_kv=obj["kv"])


def render(message,start,command):
    """Keep arguments, order and all unrelated items. Give the call pair one stable ID."""
    items=list(message["input"])
    tools=[i for i in range(start,len(items)) if items[i].get("type") in
           ("function_call","function_call_output","custom_tool_call","custom_tool_call_output")]
    require(len(tools)==2,"one command required")
    i,j=tools
    call,result=items[i],items[j]
    require(call["type"]=="function_call" and result["type"]=="function_call_output"
            and isinstance(call["call_id"],str) and call["call_id"] and result["call_id"]==call["call_id"]
            and call["name"].split(".")[-1]=="exec_command","unmatched call")
    args=strict_json(call["arguments"])
    require(project.simple_commands(args["cmd"])==[command.split()],"unmatched command")
    out,obs=project_result(result["output"],command)
    tag=identity(command)[:24]
    items[i]=dict(call,call_id="call_"+tag)
    items[j]=dict(result,call_id="call_"+tag,output=out)
    for index,prefix in ((i,"fc_"),(j,"fco_")):
        if items[index].get("id"):
            items[index]["id"]=prefix+tag
    return dict(message,input=items),dict(obs,arguments=identity(call["arguments"]))


def confirmed(calls,task):
    if len(calls)!=2 or calls[0].get("projection") is not None:
        return False
    for c in calls:
        if c.get("issue")!=0 or c.get("first_kind") not in ("argument","text"):
            return False
        if not (all(type(c.get(k)) is int and c[k]>=0 for k in ("argument_events","text_events"))
                and c["text_events"]+c["argument_events"]==c["events"]
                and c[c["first_kind"]+"_events"]>0):
            return False
    if not calls[0]["argument_events"] or not calls[1]["text_events"]:
        return False
    obs=calls[1].get("projection")
    return (isinstance(obs,dict) and set(obs)=={"arguments","raw_result","result","observed_kv"}
            and all(isinstance(obs[k],str) and re.fullmatch("[0-9a-f]{64}",obs[k])
                    for k in ("arguments","result","raw_result"))
            and type(obs["observed_kv"]) is int
            and obs["observed_kv"]==project.expected(task["context"],task["slots"]))

def gaps(rows,groups):
    """Also charge inter-submission checks to the preceding task in a sensitivity check."""
    from .agent_steps import task_result
    from .repeat_calls import exact_interval
    from .measure import paired_interval
    observed={}
    delays=[]
    for pos in range(4,len(rows)-1,5):
        header,*tasks,_=rows[pos:pos+5]
        index,cap=header["launch"]
        totals=[]
        observed[index,cap]=totals
        previous=header["ready_s"]
        for n,row in enumerate(tasks):
            item=task_result(row,groups[index]["tasks"][n],n,header["ready_s"],previous,True)
            previous=row["reading"]["finished_s"]
            extra=tasks[n+1]["reading"]["submitted_s"]-previous if n<2 else 0
            if n<2:
                delays.append(extra)
            totals.append(int(item["credit"] and item["elapsed_s"]+extra<=project.BUDGET[n]))
    changes=[sum(observed[i,512])-sum(observed[i,256]) for i in range(len(groups))]
    losses=sum(a and not b for i in range(len(groups))
               for a,b in zip(observed[i,256],observed[i,512],strict=True))
    return dict(changes=changes,lost=losses,paired_95=paired_interval(changes),
                paired_97_5=exact_interval(changes),max_gap_s=max(delays),
                credits={str(cap):sum(sum(observed[i,cap]) for i in range(len(groups))) for cap in (256,512)})

def compare_turns(rows):
    """Check digests below the wire level and resample whole paired launch triples."""
    import statistics
    from . import greedy
    from .measure import paired_interval
    pairs={}
    for row in rows:
        if "task" in row:
            i,cap,n=row["task"]
            pairs.setdefault((i,n),{})[cap]=row
    seen={k:set() for k in ("arguments","result")}
    matched={}
    raw_changes=0
    fields=("wire","input_hash","tools_hash","input_tokens","cached_tokens","output_tokens")
    for index,arms in pairs.items():
        before,after=arms[256],arms[512]
        if not (greedy.confirmed(before) and greedy.confirmed(after)):
            continue
        x,y=before["calls"],after["calls"]
        if any(a[k]!=b[k] for a,b in zip(x,y,strict=True) for k in fields):
            continue
        left,right=x[1]["projection"],y[1]["projection"]
        if any(left[k]!=right[k] for k in ("arguments","result","observed_kv")):
            continue
        for key in seen:
            seen[key].add(left[key])
        raw_changes+=left["raw_result"]!=right["raw_result"]
        matched[index]=(x,y)
    consistent=bool(len(matched)==len(pairs)==18 and all(len(s)==18 for s in seen.values()))
    timing={}
    if consistent:
        for turn in (0,1):
            def onset(c):
                return c["first_ms"]-c["queue_ms"]
            diff={k:onset(y[turn])-onset(x[turn]) for k,(x,y) in matched.items()}
            groups=[statistics.mean(diff[i,n] for n in range(3)) for i in range(6)]
            timing[str(turn+1)]=dict(earlier=sum(v<0 for v in diff.values()),mean_ms=statistics.mean(groups),
                         paired_95=paired_interval(groups),round_ms=groups,
                         argument_first=sum(calls[turn]["first_kind"]=="argument"
                                            for seqs in matched.values() for calls in seqs))
    return dict(consistent=consistent,matched_pairs=len(matched),raw_result_changes=raw_changes,
                distinct={k:len(v) for k,v in seen.items()},onset=timing)
