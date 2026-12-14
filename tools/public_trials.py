"""Reconcile synthetic test files with their original GitHub Actions receipts.

The only exportable bytes are the numbered LEDGER records already printed by
tools.report. Never copy an archive, free-form log, trace or agent transcript.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import traceback
import zipfile

from reflow.client import strict_json
from reflow.protocols import require
from .report import HEADERS, SENSITIVE

REPO="nazeeh111/Reflow"
MAX=5<<20


def github(path):
    result=subprocess.run(["gh","api","repos/"+REPO+"/"+path],capture_output=True)
    if result.returncode:
        status=re.search(rb"HTTP (\d{3})",result.stderr)
        cause=next((s for s in ("Too Many Requests","Not Found","expired","Forbidden","redirect",
                    "unsupported","timeout","rate limit","denied","unavailable","credentials","unexpected EOF")
                    if s.lower().encode() in result.stderr.lower()),"unclassified")
        code=status[1].decode("ascii") if status else "unknown"
        print(f"::notice::GitHub API exit {result.returncode}, HTTP {code}, {cause}")
    require(result.returncode==0,"failed GitHub read for "+path.split("/")[1])
    return result.stdout


def check(job):
    run=job["run"]
    source=strict_json(github(f"actions/runs/{run}"))
    require(source["id"]==run and source["head_sha"]==job["revision"] and
            source["status"]=="completed" and source["conclusion"]==job["outcome"] and
            source["event"]=="workflow_dispatch" and source["path"]==".github/workflows/live.yml" and
            source["head_repository"]["full_name"]==REPO and source["run_attempt"]==job["attempt"]==1,
            "unexpected original run")
    [observed]=strict_json(github(f"actions/runs/{run}/jobs"))["jobs"]
    require(observed["id"]==job["job"] and observed["name"]=="live" and
            observed["conclusion"]==job["outcome"] and observed["run_id"]==run and
            observed["head_sha"]==job["revision"],"unmatched job")
    [artifact]=strict_json(github(f"actions/runs/{run}/artifacts"))["artifacts"]
    require((artifact["id"],artifact["name"],artifact["digest"],artifact["size_in_bytes"])==
            (job["id"],job["archive"],job["digest"],job["bytes"]) and not artifact["expired"],
            "changed or unavailable archive")


def lines(log):
    # gh run view prefixes the timestamp with tab-separated job and step labels.
    return [re.sub(r"^(?:[^\t]*\t[^\t]*\t)?\d{4}-\d\d-\d\dT\S+Z ","",s)
            for s in log.decode("utf-8-sig","replace").splitlines()]


def job_log(job):
    """Read a single job from the workflow log archive or the job endpoint."""
    with tempfile.TemporaryDirectory() as tmp:
        result=subprocess.run(["gh","run","view",str(job["run"]),"-R",REPO,"--job",
                               str(job["job"]),"--log"],capture_output=True,cwd=tmp)
    if result.returncode==0 and result.stdout:
        return lines(result.stdout)
    return lines(github(f"actions/jobs/{job['job']}/logs"))


def observations(log,name):
    """Take an exact copy of public numbered lines. Reject missing or extra pieces."""
    require(name in HEADERS,"unregistered result")
    headers=[(n,row.split()) for n,row in enumerate(log) if row.startswith("LEDGER "+name+" ")]
    ends=[(n,row.split()) for n,row in enumerate(log) if row.startswith("END_LEDGER "+name+" ")]
    require(len(headers)==len(ends)==1,"missing or duplicate publication")
    start,(_,_,size,digest)=headers[0]
    stop,(_,_,count)=ends[0]
    require(start<stop and 0<int(size)<=MAX,"unexpected length")
    rows=[]
    for line in log[start+1:stop]:
        match=re.fullmatch(r"RESULT (\d+) (\d+) (.+)",line)
        if match is None:
            continue
        index,offset,part=match.groups()
        if int(index)==len(rows):
            rows.append("")
        require(int(index)==len(rows)-1 and int(offset)==len(rows[-1]),"lost record or offset")
        rows[-1]+=part
    body=("".join(row+"\n" for row in rows)).encode("ascii")
    require(len(body)==int(size) and len(rows)==int(count) and sha256(body).hexdigest()==digest,
            "incomplete or changed public dataset")
    for line in rows:
        record=strict_json(line.encode("ascii"))
        require(isinstance(record,dict) and HEADERS[name].intersection(record) and
                not SENSITIVE.search(line) and line.isprintable(),"non-public record")
    return body


def extract(job,raw,log):
    require(len(raw)==job["bytes"] and job["digest"]=="sha256:"+sha256(raw).hexdigest(),"different archive")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        [entry]=[x for x in z.infolist() if x.filename==job["file"]]
        require(0<entry.file_size<=MAX,"unbounded file")
        body=observations(log,job["file"])
        require(body==z.read(entry),"archived file differs from log")
    header=strict_json(body.splitlines()[0])
    revision=header.get("configuration",header).get("revision") or header.get("runner_commit")
    require(revision==job["revision"],"wrong revision")
    return body


def diagnose(log):
    """Keep only source locations, failure categories and printed test counts."""
    details=[]
    for line in log:
        line=line.replace(chr(92),"/")
        failed=re.match(r"^(?:ERROR|FAIL): (test_[a-z0-9_]{1,160}) [(](?:tests[.])?test_[a-z0-9_]+[.]",line)
        if failed:
            details.append(failed[1])
        frame=re.search(r'/(tools|research|reflow|tests)/([a-z_0-9]+\.py)", line (\d+), in ([a-z_0-9<>]+)$',line)
        if frame:
            details.append(list(frame.groups()))
        failure=re.match(r"^(ValueError|ImportError|RuntimeError|FileNotFoundError|TypeError|AssertionError|KeyError|OSError|NameError|TimeoutError|PermissionError|AttributeError|NotImplementedError|ModuleNotFoundError|UnicodeDecodeError|UnicodeEncodeError|IndexError|OverflowError):",line)
        if failure:
            details.append(failure[1])
        if re.fullmatch(r"RuntimeError: (?:reflow|unsampled|stock) failed readiness with exit (?:-?\d+|None)",line):
            details.append(line)
        if re.fullmatch(r"(?:Ran \d+ tests in [\d.]+s|FAILED \([a-z0-9=, ]+\)|OK)",line):
            details.append(line)
    return details[-15:]


def collect(job):
    check(job)
    raw=github(f"actions/artifacts/{job['id']}/zip")
    log=job_log(job)
    if zipfile.is_zipfile(io.BytesIO(raw)):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            size=sum(x.file_size for x in z.infolist() if x.filename==job["file"])
        print(f"::notice::Run {job['run']}, archive {len(raw)} bytes, selected file {size} bytes,"
              f" ledger headers {sum(s.startswith('LEDGER ') for s in log)},"
              f" result segments {sum(s.startswith('RESULT ') for s in log)}")
    body=extract(job,raw,log)
    binaries={m.group(2):m.group(1) for line in log if
              (m:=re.fullmatch(r"([a-f0-9]{64})  (build/stock-magnitude-engine|reflow/bin/reflow-engine)",line))}
    receipt=dict(job,records=len(body.splitlines()),sha256=sha256(body).hexdigest(),binaries=binaries,
                 diagnostics=diagnose(log))
    return body,receipt


def export(spec,dest):
    jobs=strict_json(spec.read_bytes())
    require(0<len(jobs)<=12 and len({j["job"] for j in jobs})==len(jobs) and
            len({j["run"] for j in jobs})==len(jobs),"duplicate jobs")
    dest.mkdir(parents=True,exist_ok=False)
    receipts=[]
    for job in jobs:
        require(re.fullmatch("[a-z0-9-]+",job["name"]) and job["file"] in HEADERS,"unsupported selection")
        try:
            data,receipt=collect(job)
        except Exception as exc:
            # Report the failed check even on clients without a log viewer.
            # Do not echo the exception message, log text or signed URLs.
            frames=traceback.extract_tb(exc.__traceback__)
            checks=[f"{f.name} at {f.lineno}" for f in frames if f.filename==__file__]
            print(f"::error::Run {job['run']} failed {type(exc).__name__}, " + ", ".join(checks))
            raise RuntimeError("receipt reconciliation stopped") from None
        (dest/(job["name"]+".jsonl")).write_bytes(data)
        receipts.append(receipt)
        print(job["name"],receipt["records"],receipt["sha256"])
    (dest/"receipts.json").write_text(json.dumps(receipts,sort_keys=True,indent=2)+"\n",encoding="ascii")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("spec",type=Path)
    cli.add_argument("dest",type=Path)
    args=cli.parse_args()
    export(args.spec,args.dest)
