"""Exercise all four benchmark prompt families without model inference or scheduling."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from reflow.models import CATALOG, digest
from reflow.protocols import require
from research import gpu_inputs as inputs
from research.measure import identity
from research.nvidia import gpu_trace, interruption_inputs
from tools import renderer as r

CONTEXT=4096


def domain():
    # trace() varies n in range(10,90) at four positions. Collect actual
    # requests from the unchanged generator, never reconstruct the prose.
    indexed={}
    for seed in range(4096):
        for job in gpu_trace(seed,8):
            key=job["expected"],job["id"]%4
            body=job["body"]
            require(indexed.setdefault(key,body)==body,"unexpected additional request dimension")
        if len(indexed)==320:
            break
    require(set(indexed)=={(n,i) for n in range(10,90) for i in range(4)},"missing request family")
    cases=[(("long-text","schema","tools","short-text")[i],indexed[n,i]) for n,i in sorted(indexed)]
    for i in range(3):
        follow,probes=interruption_inputs(i,CONTEXT)
        cases.extend([("follow",follow),*probes])
    require(len({identity(b) for _,b in cases})==len(cases)==329,"repeated request")
    return cases


def emit(row):
    print("COVERAGE",json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),flush=True)


def measure():
    r.verify()
    r.native.verify(r.native.INPUTS)
    cases=domain()
    emit(dict(revision=os.environ["REFLOW_REVISION"],bodies=identity(cases),count=len(cases),
              native=r.native.build.LOCK["magnitude"]["commit"],patch=digest(r.native.build.PATCH),
              reference=inputs.CORE,weights=CATALOG[inputs.MODEL]["sha256"],template=inputs.MATCHED_TEMPLATE,
              tokenizer=inputs.TOKENIZER_SHA,wheels=digest(r.LOCK),context=CONTEXT,
              components=identity(r.FILES|r.PARSER),inference=False,gpu_measured=False))
    observed=r.native.prepared([body for _,body in cases])
    for arm in r.native.ARMS:
        rec=observed[arm]
        require(len(rec["cases"])==len(cases) and rec["combined_rejected"] is True,
                "incomplete native comparison")
    passed=True
    with tempfile.TemporaryDirectory(dir=r.native.HOME) as tmp:
        folder=Path(tmp)
        template=folder/"matched.jinja"
        inputs.write_template(r.SOURCE,template)
        with r.launch(folder,template) as (port,key):
            for i,(kind,body) in enumerate(cases):
                left,right=[observed[arm]["cases"][i] for arm in r.native.ARMS]
                same_text=left["text"]==right["text"]
                ids=left["tokens"]
                ok=bool(ids and all(type(n) is int and 0<=n<2**31 for n in ids)
                        and same_text and ids==right["tokens"]==left["same_text_reference"]==right["same_text_reference"])
                status,reply=r.request(port,key,body)
                row=dict(index=i,kind=kind,body=identity(body),count=len(ids),status=status,
                         stock=identity(ids),overlay=identity(right["tokens"]),same_native=ok)
                if status==200:
                    wire=dict(reply["sampling_params"])
                    decoded=r.decoding_check(wire,r.parse(reply),body)
                    sequence=reply["token_ids"]
                    ok &= (reply["model"]=="fixed" and reply["stream"] is True
                           and sequence==ids and identity(sequence)==row["stock"] and decoded["decoding_match"])
                    row.update(vllm=identity(sequence),**decoded)
                else:
                    ok=False
                emit(dict(row,match=ok))
                passed &= ok
    r.verify()
    r.native.verify(r.native.INPUTS)
    emit(dict(verified_end=True,passed=passed))
    require(passed,"unmatched input domain")


if __name__=="__main__":
    measure()
