"""Run the pinned vLLM argument parser and engine argument constructor on CPU."""
from __future__ import annotations

from argparse import Namespace
from importlib import metadata
import json
import os
from pathlib import Path
import sys
import tempfile

from reflow.models import CATALOG, digest, Library
from reflow.protocols import require
from research import nvidia, gpu_inputs
from research.measure import identity
from . import check_gpu_inputs, renderer as r

SOURCES={
    "vllm/entrypoints/launchers/cli_args.py":"c26330deb1bffb27b4ddbdc508a02ffd06efd5b201dba7d077d288e3b6ec2a8e",
    "vllm/utils/argparse_utils.py":"fe7abd5c4478091935779b9a9a57f929f8f64cdf51ddf024e198ad5b34ee0b59",
    **{k:v for k,v in gpu_inputs.SOURCES.items() if k.startswith("vllm/")},
}
PORT=8811  # Parsed only. Never bind a port in this check.


def verify():
    r.verify()
    dist=metadata.distribution("vllm")
    for path,sha in SOURCES.items():
        require(digest(Path(dist.locate_file(path)))==sha,"launcher source mismatch "+path)
    require(os.environ.get("VLLM_PLUGINS")=="" and os.environ.get("HF_HUB_OFFLINE")=="1",
            "expected an offline parser without extensions")
    check_gpu_inputs.verify(r.native.INPUTS)


def arms():
    return [arm for arm in nvidia.grid(4,1<<30) if arm.engine=="vllm"]


def expected(arm):
    return dict(model=True,tokenizer=True,template=True,config=True,projector=True,served=True,
                trust_remote_code=False,language_model_only=True,generation_config="vllm",seed=11,
                dtype="half",kv_dtype="auto",prefix=arm.prefix,kv_bytes=arm.kv_bytes,
                prefill=arm.prefill,slots=arm.slots,context=4096,chunked=True,
                eager=arm.capture is False,mode=("FULL_DECODE_ONLY" if arm.capture else
                                                "NONE" if arm.capture is None else None),
                sizes=sorted({1,arm.slots,max(1,arm.slots//2)}) if arm.capture else None,
                token_details=True,tools=True,parser="qwen3_coder",loopback=True)


def capture(args,front,engine):
    opt=engine.compilation_config
    mode=opt.cudagraph_mode
    return dict(model=engine.model==str(args.weights),tokenizer=engine.tokenizer==str(args.tokenizer),
                template=front.chat_template==str(args.trial_dir/"matched.jinja"),
                config=engine.hf_config_path==str(args.tokenizer),
                projector=engine.model_loader_extra_config==dict(mm_proj=str(args.projector)),
                served=engine.served_model_name in ("fixed",["fixed"]),
                trust_remote_code=engine.trust_remote_code,language_model_only=engine.language_model_only,
                generation_config=engine.generation_config,seed=engine.seed,dtype=engine.dtype,
                kv_dtype=engine.kv_cache_dtype,prefix=engine.enable_prefix_caching,
                kv_bytes=engine.kv_cache_memory_bytes,prefill=engine.max_num_batched_tokens,
                slots=engine.max_num_seqs,context=engine.max_model_len,chunked=engine.enable_chunked_prefill,
                eager=engine.enforce_eager,mode=getattr(mode,"name",mode),sizes=opt.cudagraph_capture_sizes,
                token_details=front.enable_prompt_tokens_details,tools=front.enable_auto_tool_choice,
                parser=front.tool_call_parser,loopback=(front.host,front.port)==("127.0.0.1",PORT))


def emit(obj):
    print("ARGUMENTS",json.dumps(obj,sort_keys=True,allow_nan=False,separators=(",",":")),flush=True)


def manifest(revision,version,count):
    return dict(revision=revision,count=count,vllm=version,source=identity(SOURCES),
                commit=gpu_inputs.CORE,wheels=digest(r.LOCK),tokenizer=gpu_inputs.TOKENIZER_SHA,
                template=gpu_inputs.MATCHED_TEMPLATE,weights=CATALOG[gpu_inputs.MODEL]["sha256"],
                projector=gpu_inputs.PROJECTOR,inference=False,gpu_measured=False,loader_executed=False)


def recount(observations,revision):
    """Rebuild every expected option from the grid using only recorded parser output."""
    import re
    choices=arms()
    require(len(choices)==len(set(choices))==48 and len(observations)==51
            and re.fullmatch("[0-9a-f]{40}",revision),"incomplete argument check")
    first,controls,*rows,last=observations
    require(identity(first)==identity(manifest(revision,gpu_inputs.VLLM+"+cpu",len(choices)))
            and identity(controls)==identity(dict(no_tool_parser_rejected=True,kv_override=768<<20)),
            "changed comparison inputs or failed controls")
    hits=set()
    for arm,row in zip(choices,rows,strict=True):
        require(row["arm"]==arm.name and row["passed"] is True and
                identity(row["parsed"])==identity(expected(arm)),"changed engine arguments")
        hits.add(identity(row["parsed"]))
    require(len(hits)==len(choices) and identity(last)==identity(dict(matched=len(hits),verified_end=True)),
            "incomplete or repeated grid")
    return dict(matched=len(hits),gpu_measured=False,loader_executed=False,inference=False)


def measure():
    verify()
    from vllm.engine.arg_utils import AsyncEngineArgs
    from vllm.entrypoints.launchers.cli_args import make_arg_parser,validate_parsed_serve_args
    from vllm.entrypoints.serve.utils.api_utils import cli_env_setup
    from vllm.utils.argparse_utils import FlexibleArgumentParser
    cli_env_setup()
    choices=arms()
    require(len(choices)==48 and len(set(choices))==48,"different tuning grid")
    emit(manifest(os.environ["REFLOW_REVISION"],metadata.version("vllm"),len(choices)))
    matches=0
    with tempfile.TemporaryDirectory(dir=r.native.HOME) as tmp:
        root=r.native.INPUTS
        args=Namespace(weights=Library(root/"profile").path(gpu_inputs.MODEL),
                       tokenizer=r.SOURCE,projector=root/"mmproj-BF16.gguf",context=4096,trial_dir=Path(tmp))
        gpu_inputs.write_template(args.tokenizer,args.trial_dir/"matched.jinja")
        parser=make_arg_parser(FlexibleArgumentParser())
        original=nvidia.command(choices[0],args,PORT)[3:]
        without_parser=original[:]
        pos=without_parser.index("--tool-call-parser")
        del without_parser[pos:pos+2]
        rejected=False
        try:
            validate_parsed_serve_args(parser.parse_args(without_parser))
        except (TypeError,ValueError,SystemExit):
            rejected=True
        changed=original[:]
        changed[changed.index("--kv-cache-memory-bytes")+1]=str(768<<20)
        front=parser.parse_args(changed)
        validate_parsed_serve_args(front)
        experiment=capture(args,front,AsyncEngineArgs.from_cli_args(front))
        emit(dict(no_tool_parser_rejected=rejected,kv_override=experiment["kv_bytes"]))
        require(rejected and experiment["kv_bytes"]==768<<20,"failed non-default parser controls")
        for arm in choices:
            cmd=nvidia.command(arm,args,PORT)
            require(cmd[:3]==[sys.executable,"-m","vllm.entrypoints.launchers.api_server.entry"],
                    "different server entry point")
            stage="parse"
            record=dict(arm=arm.name,passed=False)
            try:
                front=parser.parse_args(cmd[3:])
                stage="validate"
                validate_parsed_serve_args(front)
                stage="engine arguments"
                engine=AsyncEngineArgs.from_cli_args(front)
                stage="projection"
                values=capture(args,front,engine)
                record.update(parsed=values,passed=identity(values)==identity(expected(arm)))
            except (SystemExit,Exception) as exc:
                record.update(failure=type(exc).__name__,stage=stage)
            emit(record)
            matches+=int(record["passed"])
        require(digest(args.trial_dir/"matched.jinja")==gpu_inputs.MATCHED_TEMPLATE,
                "changed trial template")
    verify()
    emit(dict(verified_end=True,matched=matches))
    require(matches==len(choices),"the upstream parser did not preserve the whole tuning grid")


if __name__=="__main__":
    measure()
