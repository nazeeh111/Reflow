"""Read back release checks for the current revision, without publishing raw logs."""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import re
import zipfile

from reflow.client import strict_json
from reflow.protocols import require
from tools.public_trials import check, diagnose, extract, github, job_log, sha256, SENSITIVE

WORKFLOWS={"native","release","live"}
ALLOWED={"disconnected-qwen35-4b-smoke":"observations.jsonl",
         "disconnected-qwen35-4b-codex-steps-a":"codex-steps.jsonl",
         "disconnected-qwen35-4b-codex-steps-b":"codex-steps.jsonl",
         "disconnected-qwen35-4b-codex-matched-a":"codex-matched.jsonl",
         "disconnected-qwen35-4b-codex-matched-b":"codex-matched.jsonl",
         "disconnected-qwen35-4b-codex-greedy-a":"codex-greedy.jsonl",
         "disconnected-qwen35-4b-codex-greedy-b":"codex-greedy.jsonl",
         "disconnected-qwen35-4b-codex-project":"project.jsonl",
         "disconnected-qwen35-4b-intermediate-a":"intermediate.jsonl",
         "disconnected-qwen35-4b-intermediate-b":"intermediate.jsonl",
         "disconnected-qwen35-08b-guidance-a":"guidance.jsonl",
         "disconnected-qwen35-08b-guidance-b":"guidance.jsonl"}
ASSET=r"Reflow-0[.]1[.]0-native-(?:macos[.]pkg|windows[.]zip|linux-amd64[.]deb)"
FILE=r"(?:"+ASSET+r"|RESULTS[.]html|CHECKS[.]json|SOURCE[.]txt)"
DIGEST="[0-9a-f]{64}"
SYSTEM="(?:linux|win32|darwin)"
MODEL="(?:qwen3-06b|qwen35-08b)"
ENGINE="(?:magnitude|llama)"
# One line per observed fact, with no repository paths, code, CLI input,
# environment, account names, file contents or general-purpose log fields.
PATTERNS=tuple(map(re.compile,(
    r"Ran \d+ tests in [0-9.]+s",r"OK(?: \(skipped=\d+\))?",r"packaged CLI plan passed on "+SYSTEM,
    DIGEST+"  "+FILE,DIGEST+"  SHA256SUMS",FILE+": OK",
    r"\d+x\d+ checked \d+ widgets",
    rf"Preflight {SYSTEM} {MODEL} \[(?:'--[a-z-]+', '\d+'(?:, )?)+\] likely needed \d+ available \d+ reasons \[\]",
    rf"Installed plan {SYSTEM} {MODEL} \d+ {DIGEST}",
    rf"Installed worker {SYSTEM} {MODEL} {ENGINE} [0-9.e+-]+",
    rf"Installed hint {SYSTEM} {DIGEST} (?:True|False)",
    rf"Installed instruction {SYSTEM} (?:separate|repeat)",
    rf"Package inventory (?:macos|windows|linux) [1-9][0-9]* {DIGEST}",
    rf"Installed entry (?:linux loopback|(?:darwin|win32) local-file) {DIGEST} 12 3 closed",
    rf"Installed diagnostic {SYSTEM} {MODEL} {ENGINE} [01]",
    rf"Mixed suite {SYSTEM} {MODEL} [123]",
    rf"Installed pass {MODEL} (?:chat|messages|responses) (?:text|tools|schema|cancel)",
    rf"Installed outcomes {SYSTEM} {MODEL} {DIGEST} \[\]",
    rf"Verified local GGUF import {SYSTEM} {DIGEST}",
    rf"Verified {ASSET} {DIGEST}",
    r"Installed interruption [012] (?:prefill|decode) "
    r"\{(?:'prefill': \d+, 'prompt': \d+|'visible_chunks': \d+)\} "
    r"\{'sha256': '[0-9a-f]{64}', 'completion_tokens': \d+, 'prompt_tokens': \d+\}",
)))


def facts(log):
    retained=[]
    for raw in log:
        line=raw.strip()
        if len(line)>2400 or SENSITIVE.search(line):
            continue
        if any(rule.fullmatch(line) for rule in PATTERNS):
            retained.append(line)
        if line.startswith("DESKTOP_LIVE "):
            ui=strict_json(line[13:].encode("ascii"))
            allowed={"calibration_attempts","calibration_correct","calibration_outcomes","calibration_total_s",
                     "cancelled","context","mixed","model","platform","profile_undone","rejected",
                     "responses_completed","responses_started","slots","stopped","weights","worker","structured"}
            require(set(ui)<=allowed and ui["model"]=="checked" and re.fullmatch(SYSTEM,ui["platform"])
                    and all(re.fullmatch(DIGEST,ui[k]) for k in ("weights","worker")),"unexpected UI data")
            def numeric(x):
                return (x is None or type(x) in (bool,int,float) or isinstance(x,dict)
                        and all(re.fullmatch("[a-z0-9_]{1,35}",k) and numeric(v) for k,v in x.items()))
            require(all(numeric(v) for k,v in ui.items() if k not in ("platform","model","worker","weights")),
                    "non-numerical UI observations")
            retained.append("DESKTOP_LIVE "+json.dumps(ui,sort_keys=True,allow_nan=False))
    return retained


def assignments(sha,study="guidance"):
    """Require the two original live workflow dispatches for this revision."""
    model={"guidance":"qwen35-08b","intermediate":"qwen35-4b","codex-steps":"qwen35-4b",
           "codex-greedy":"qwen35-4b","codex-matched":"qwen35-4b"}[study]
    page=strict_json(github(f"actions/workflows/live.yml/runs?head_sha={sha}&event=workflow_dispatch&per_page=100"))
    rows=sorted(page["workflow_runs"],key=lambda r:r["run_number"])
    require(page["total_count"]==len(rows)==2 and len({r["id"] for r in rows})==2
            and rows[0]["run_number"]<rows[1]["run_number"],"missing or additional live dispatch")
    for panel,r in zip("ab",rows,strict=True):
        require(r["head_sha"]==sha and r["event"]=="workflow_dispatch" and r["run_attempt"]==1
                and r["path"]==".github/workflows/live.yml" and r["head_repository"]["full_name"]=="nazeeh111/Reflow"
                and r["display_title"]==f"Disconnected {study}-{panel} on {model}",
                "unexpected original assignment")
    return {panel:r["id"] for panel,r in zip("ab",rows,strict=True)}


def bind_assignment(obs,body):
    """Tie the embedded assignment to the workflow, independently of input order."""
    cfg=strict_json(body.splitlines()[0])["configuration"]
    study=Path(obs["file"]).stem
    panel=obs["archive"][-1]
    require(obs["file"]==ALLOWED.get(obs["archive"]) and panel in ("a","b")
            and cfg["revision"]==obs["revision"] and cfg["study"]==study and cfg["panel"]==panel
            and type(cfg["attempt"]) is int and cfg["attempt"]==obs["attempt"]==1
            and type(cfg["run"]) is int and cfg["run"]==obs["run"]==obs["assignments"][panel],
            "archive contains another assignment")


def planner_inventory(source, log):
    """Locate this panel's evidence even if startup failed before acquisition."""
    match=re.fullmatch(r"Disconnected (codex-(?:steps|greedy|matched))-([ab]) on qwen35-4b",
                       source.get("display_title",""))
    require(match is not None,"unrecognized planner panel")
    study,panel=match.groups()
    run=source["id"]
    name=study+".jsonl"
    archive="disconnected-qwen35-4b-"+study+"-"+panel
    items=strict_json(github(f"actions/runs/{run}/artifacts"))["artifacts"]
    seen=dict(file=name,panel=panel,archive=archive,artifact=None,ledger_bytes=None,
              headers=sum(line.startswith("LEDGER "+name+" ") for line in log),
              ends=sum(line.startswith("END_LEDGER "+name+" ") for line in log))
    if items:
        [item]=items
        require(item["name"]==archive and not item["expired"] and type(item["id"]) is int,
                "unexpected planner archive")
        data=github(f"actions/artifacts/{item['id']}/zip")
        require(item["size_in_bytes"]==len(data) and item["digest"]=="sha256:"+sha256(data).hexdigest(),
                "planner archive changed")
        seen["artifact"]={k:item[k] for k in ("id","digest","size_in_bytes")}
        with zipfile.ZipFile(io.BytesIO(data)) as saved:
            entries=[f for f in saved.infolist() if f.filename==name]
            require(len(entries)<=1,"ambiguous ledger")
            seen["ledger_bytes"]=entries[0].file_size if entries else 0
    return seen


def planner_failure(source, job, log):
    """Absent evidence never earns a pass or implies zero client submissions."""
    require(source["conclusion"]==job["conclusion"]=="failure","failure only")
    obs=planner_inventory(source,log)
    if obs["ledger_bytes"] and obs["headers"]==obs["ends"]==1:
        return None  # Full ledger must go through the normal digest checks.
    ids=assignments(source["head_sha"],Path(obs["file"]).stem)
    require(ids[obs["panel"]]==source["id"],"replaced assignment")
    steps=[s for s in job["steps"] if s["name"]=="Exercise servers without external network interfaces"]
    skipped=(len(steps)==1 and steps[0]["conclusion"]=="skipped" and not obs["ledger_bytes"]
             and obs["headers"]==obs["ends"]==0)
    return dict(obs,revision=source["head_sha"],assignments=ids,run=source["id"],job=job["id"],attempt=1,
                outcome="failure",planned=36,submitted=0 if skipped else None,unstarted=36 if skipped else None,
                unknown=0 if skipped else 36,qualified=False)


def trial(result,folder,job,log):
    run=result["run"]
    [archive]=strict_json(github(f"actions/runs/{run}/artifacts"))["artifacts"]
    name=archive["name"]
    require(name in ALLOWED,"only the declared isolated studies are supported")
    obs=dict(run=run,revision=result["revision"],job=job["id"],file=ALLOWED[name],
             attempt=job["run_attempt"],archive=name,outcome=job["conclusion"],id=archive["id"],
             bytes=archive["size_in_bytes"],digest=archive["digest"])
    if obs["file"] in ("guidance.jsonl","intermediate.jsonl","codex-steps.jsonl","codex-greedy.jsonl","codex-matched.jsonl"):
        original=assignments(result["revision"],Path(obs["file"]).stem)
        require(original[name[-1]]==run,"replacement dispatch")
        obs["assignments"]=original
    check(obs)
    body=extract(obs,github(f"actions/artifacts/{obs['id']}/zip"),log)
    if "assignments" in obs:
        bind_assignment(obs,body)
    (folder/f"job-{job['id']}.jsonl").write_bytes(body)
    return dict(obs,records=len(body.splitlines()),sha256=sha256(body).hexdigest())


def summarize(run,sha,folder):
    source=strict_json(github(f"actions/runs/{run}"))
    kind=Path(source["path"]).stem
    require(source["head_repository"]["full_name"]=="nazeeh111/Reflow" and
            source["head_sha"]==sha and source["run_attempt"]==1 and source["id"]==run
            and source["event"]=="workflow_dispatch" and source["status"]=="completed"
            and source["conclusion"] in ("success","failure") and kind in WORKFLOWS
            and source["path"]==f".github/workflows/{kind}.yml","different revision or workflow")
    jobs=strict_json(github(f"actions/runs/{run}/jobs?per_page=100"))["jobs"]
    result=dict(run=run,revision=sha,workflow=kind,outcome=source["conclusion"],jobs=[])
    for job in jobs:
        require(job["run_id"]==run and job["head_sha"]==sha and job["run_attempt"]==1
                and job["status"]=="completed","wrong job")
        if job["conclusion"]=="skipped":
            continue
        log=job_log(dict(run=run,job=job["id"]))
        entry=dict(id=job["id"],outcome=job["conclusion"],facts=facts(log),diagnostics=diagnose(log))
        if kind=="live":
            missing=None
            if source["conclusion"]=="failure" and re.fullmatch(
                    r"Disconnected codex-(?:steps|greedy|matched)-[ab] on qwen35-4b",source.get("display_title","")):
                missing=planner_failure(source,job,log)
            if missing is None:
                entry["trial"]=trial(result,folder,job,log)
            else:
                entry["unavailable"]=missing
        result["jobs"].append(entry)
    require(result["jobs"],"no jobs found")
    raw=json.dumps(result,indent=2,sort_keys=True,allow_nan=False)+"\n"
    require(not SENSITIVE.search(raw),"private output in summary")
    (folder/f"run-{run}.json").write_text(raw,encoding="ascii")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    opts=parser.parse_args()
    requested=os.environ["TRIALS"].split(",")
    require(1<=len(requested)==len(set(requested))<=8 and all(re.fullmatch("[1-9][0-9]{7,15}",v)
            for v in requested),"specify one to eight distinct numeric run identifiers")
    opts.folder.mkdir(exist_ok=False,parents=True)
    for number in requested:
        try:
            summarize(int(number),os.environ["GITHUB_SHA"],opts.folder)
        except Exception as exc:
            import traceback
            frames=traceback.extract_tb(exc.__traceback__)
            trace=[f"{f.name} at {f.lineno}" for f in frames if f.filename.endswith(("qualification.py","public_trials.py"))]
            print(f"::error::Check {number}, {type(exc).__name__}, "+", ".join(trace))
            raise RuntimeError("could not reconcile the selected run") from None
