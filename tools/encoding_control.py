"""Compare offline template preparations to recorded native inputs. No model execution."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from reflow.client import strict_json
from reflow.models import digest, MiB, private_dir
from reflow.protocols import require
from research import gpu_inputs as inputs
from research.measure import identity
from research.nvidia import gpu_trace, tokenizer_identity
from tools import check_encoding as original
from tools.check_gpu_inputs import download
from tools.offline_codex import isolation

OBSERVED=original.build.ROOT/"evidence"/"encoding.json"
RECORD_SHA="67c19e5f0d526b93c0614a2440ff698d9156a3f408b23e7d5a7dba490c6188a5"
# The exact instruction for a required parallel call in the locked engine's
# inference/engine/chat/src/templates.rs. The comparison has no other tool case.
REQUIRED="Call at least one of the supplied tools to answer this request."


def trial_template(publisher):
    # Only for the supplied one-user, required-tool benchmark. Neither the
    # shipped template nor the reference user's message is modified on disk.
    return ("{%- if tools -%}{%- set messages = [{'role':'system','content':"+
            json.dumps(REQUIRED)+"}] + messages -%}{%- endif -%}"+publisher)


def stage():
    where=private_dir(original.INPUTS/"tokenizer")
    for name in inputs.TOKENIZER:
        download(f"https://huggingface.co/Qwen/Qwen3.5-0.8B/resolve/{inputs.QWEN}/{name}",where/name,16*MiB)
    require(tokenizer_identity(where)==inputs.TOKENIZER_SHA,"unexpected tokenizer")


def controls():
    require(digest(OBSERVED)==RECORD_SHA,"encoding receipt changed")
    report=strict_json(OBSERVED.read_bytes())
    data=report["observations"]
    require((report["job"],report["outcome"])==(151504720057,"failure") and len(data)==19 and
            data[0]["seed"]==original.SEED and data[0]["tokenizer"]==inputs.TOKENIZER_SHA and
            data[0]["patch"]==digest(original.build.PATCH) and
            data[0]["wheels"]==digest(original.build.ROOT/"tools/encoding-requirements.txt"),
            "different experiment")
    require(data[1]["mode"]=="stock" and data[10]==dict(data[1],mode="overlay") and
            data[1]["combined_rejected"] is True,"different templates or combined controls")
    jobs=gpu_trace(original.SEED,4)
    for body,left,right in zip(jobs,data[2:10],data[11:],strict=True):
        require(left["arm"]=="stock" and right==dict(left,arm="overlay") and
                left["index"]==body["id"] and left["mode"]==body["mode"] and left["body"]==identity(body["body"])
                and left["same_reencoding"] and left["native_ids"]==left["reencoded_ids"],
                "mismatched input or native control")
    return data[2:10]


def measure():
    require(isolation() and os.geteuid()!=0,"requires isolated unprivileged process")
    where=original.INPUTS/"tokenizer"
    require(tokenizer_identity(where)==inputs.TOKENIZER_SHA,"unverified reference assets")
    ref=controls()
    template=(where/"chat_template.jinja").read_text(encoding="utf-8")
    variant=trial_template(template)
    bodies=[task["body"] for task in gpu_trace(original.SEED,4)]
    for b in bodies:
        require(len(b["messages"])==1 and b["messages"][0]["role"]=="user" and
                (not b.get("tools") or b["tool_choice"]=="required" and b.get("parallel_tool_calls",True) is True),
                "different conversation or tool policy")
    publisher,baseline=original.publisher(bodies)
    _,adapted=original.publisher(bodies,template=variant)
    def sha(text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    print("CONTROL",json.dumps(dict(revision=os.environ["REFLOW_REVISION"],reference=RECORD_SHA,
              publisher=publisher,template=sha(template),variant=sha(variant),
              gpu_measured=False,vllm_measured=False),sort_keys=True),flush=True)
    passed=True
    for row,x,y in zip(ref,baseline,adapted,strict=True):
        require(identity(x["tokens"])==row["reference_ids"] and sha(x["text"])==row["reference_prompt"],
                "initial reference changed")
        ids=identity(y["tokens"])
        text=sha(y["text"])
        match=ids==row["native_ids"] and text==row["native_prompt"]
        print("CONTROL",json.dumps(dict(index=row["index"],body=row["body"],original=identity(x["tokens"]),
              control_ids=ids,control_prompt=text,control_count=len(y["tokens"]),match=match),
              sort_keys=True),flush=True)
        passed &= match
    require(isolation() and tokenizer_identity(where)==inputs.TOKENIZER_SHA,"changed environment")
    require(passed,"instruction alone did not restore matched inputs")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prepare",action="store_true")
    if p.parse_args().prepare:
        stage()
    else:
        measure()
