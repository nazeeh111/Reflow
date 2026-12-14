"""Cross-check the GeForce harness inputs on CPU. No inference and no vLLM process."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from reflow.client import strict_json
from reflow.models import CATALOG, digest
from reflow.protocols import require
from research import gpu_inputs
from research.measure import identity
from research.nvidia import gpu_trace, tokenizer_identity
from tools import build
from tools.check_gpu_inputs import verify
from tools.offline_codex import isolation

SEED=17
HOME=build.ROOT/"work"
INPUTS=HOME/"inputs"
BIN=HOME/"encoders"
ARMS=("stock","overlay")


def compile_tests():
    require(os.environ.get("RUNNER_KIND")=="github-hosted","only compile in a disposable environment")
    require(subprocess.check_output(["rustc","--version"],text=True).startswith("rustc 1.91.1 "),"toolchain changed")
    repo=build.checkout("magnitude",build.ROOT/"build/encoding-source",False)
    build.check_inputs(repo)
    BIN.mkdir(mode=0o700)
    target=build.ROOT/"build/encoding-target"
    serving=repo/"inference/engine/serving/src/tests.rs"
    chat=repo/"inference/engine/chat/tests/reflow_encoding_chat.rs"
    require(not chat.exists() and digest(serving)=="dde8ccde0d0e42f9ca4707819bd0e539c8880f96d25a441d7421ef4e17b00c8c",
            "unexpected test inputs")
    with serving.open("ab") as out:
        out.write((build.ROOT/"research/encoding_adapter.rs").read_bytes())
    with chat.open("xb") as out:
        out.write((build.ROOT/"research/encoding_chat.rs").read_bytes())
    for arm in ARMS:
        if arm=="overlay":
            build.run("git","apply",build.PATCH,cwd=repo)
        for case,package,target_name,flags in (
            ("adapter","magnitude-serving","magnitude_serving",["--lib"]),
            ("chat","magnitude-chat","reflow_encoding_chat",["--test","reflow_encoding_chat"])):
            result=subprocess.run(["cargo","test","--no-run","--locked","--message-format=json-render-diagnostics",
                                  "--target-dir",str(target),"-j","3","-p",package,*flags],
                                  cwd=repo/"inference",stdout=subprocess.PIPE,check=True)
            rows=map(json.loads,result.stdout.splitlines())
            [exe]=[Path(r["executable"]) for r in rows if r["reason"]=="compiler-artifact" and
                   r["target"]["name"]==target_name and r.get("executable") and r["profile"]["test"]]
            shutil.copy2(exe,BIN/(arm+"-"+case))


def summary(native,reference):
    rows=[]
    for request,entry,other in zip(gpu_trace(SEED,4),native["cases"],reference,strict=True):
        ids=entry["tokens"]
        control=entry["same_text_reference"]
        hf=other["tokens"]
        require(all(seq and all(type(v) is int and 0<=v<2**31 for v in seq) for seq in (ids,control,hf)),
                "empty or invalid token sequence")
        shared=next((i for i,(x,y) in enumerate(zip(ids,hf)) if x!=y),min(len(ids),len(hf)))
        def text_hash(s):
            return hashlib.sha256(s.encode("utf-8")).hexdigest()
        rows.append(dict(index=request["id"],mode=request["mode"],body=identity(request["body"]),
                         native_prompt=text_hash(entry["text"]),reference_prompt=text_hash(other["text"]),
                         native_ids=identity(ids),reference_ids=identity(hf),reencoded_ids=identity(control),
                         native_count=len(ids),reference_count=len(hf),common_prefix=shared,
                         same_text=entry["text"]==other["text"],same_ids=ids==hf,same_reencoding=ids==control))
    return dict(header=native["header"],combined_rejected=native["combined_rejected"],rows=rows)


def publisher(cases,*,template=None):
    # Verified data-only files in an offline environment. No custom model class.
    import transformers
    import tokenizers
    require((transformers.__version__,tokenizers.__version__)==("5.10.4","0.22.2"),"wrong tokenizer packages")
    tok=transformers.AutoTokenizer.from_pretrained(str(INPUTS/"tokenizer"),local_files_only=True,trust_remote_code=False)
    output=[]
    for body in cases:
        params=dict(conversation=body["messages"],tools=body.get("tools"),add_generation_prompt=True,
                    **body["chat_template_kwargs"])
        if template is not None:
            params["chat_template"]=template
        text=tok.apply_chat_template(**params,tokenize=False)
        ids=tok.apply_chat_template(**params,tokenize=True,return_dict=False)
        require(tok.encode(text,add_special_tokens=False)==ids,"inconsistent reference rendering")
        output.append(dict(text=text,tokens=ids))
    return type(tok).__name__,output


def prepared(cases):
    observations={}
    for arm in ARMS:
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            work=Path(tmp)
            (work/"requests.json").write_text(json.dumps(cases),encoding="ascii")
            env=dict(REFLOW_CASES=tmp,REFLOW_INPUTS=str(INPUTS),RAYON_NUM_THREADS="2")
            for name in ("adapter","chat"):
                subprocess.run([str(BIN/(arm+"-"+name)),"reflow_encoding_"+name,"--test-threads=1"],
                               cwd=work,env=env,timeout=240,check=True)
            d=strict_json((work/"encoded.json").read_bytes())
            observations[arm]=d
    return observations


def measure():
    require(isolation() and os.geteuid()!=0,"requires unprivileged loopback-only CPU test")
    verify(INPUTS)
    cases=[job["body"] for job in gpu_trace(SEED,4)]
    tokenizer,reference=publisher(cases)
    observations={arm:summary(d,reference) for arm,d in prepared(cases).items()}
    require(isolation() and tokenizer_identity(INPUTS/"tokenizer")==gpu_inputs.TOKENIZER_SHA,"changed environment")
    info=dict(revision=os.environ["REFLOW_REVISION"],magnitude=build.LOCK["magnitude"]["commit"],
              patch=digest(build.PATCH),wheels=digest(build.ROOT/"tools/encoding-requirements.txt"),
              weights=CATALOG[gpu_inputs.MODEL]["sha256"],tokenizer=gpu_inputs.TOKENIZER_SHA,
              publisher=tokenizer,seed=SEED,concurrency=4,gpu_measured=False,vllm_measured=False)
    require(re.fullmatch("[a-f0-9]{40}",info["revision"]),"missing revision")
    print("ENCODING",json.dumps(info,sort_keys=True),flush=True)
    for mode,d in observations.items():
        print("ENCODING",json.dumps(dict(mode=mode,header=d["header"],
                                        combined_rejected=d["combined_rejected"]),sort_keys=True),flush=True)
        for row in d["rows"]:
            print("ENCODING",json.dumps(dict(arm=mode,**row),sort_keys=True),flush=True)
    require(observations["stock"]==observations["overlay"],"native control and overlay differ")
    require(all(row["same_reencoding"] for row in observations["stock"]["rows"]),
            "publisher encodes the same string differently")
    # Mismatched provider formatting is a useful preflight result. It blocks any
    # claim of identical input, even if both tokenizers encode the same bytes alike.
    require(all(r["same_ids"] and r["same_text"] for r in observations["stock"]["rows"]),
            "different reference prompt or token IDs")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--compile",action="store_true")
    if cli.parse_args().compile:
        compile_tests()
    else:
        measure()
