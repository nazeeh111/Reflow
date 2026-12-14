"""Rehearse the fixed-weight loading prerequisites on CPU without importing a CUDA extension."""
import argparse
import json
import os
from pathlib import Path
import time
from urllib.request import build_opener, urlopen

from reflow.client import strict_json
from reflow.models import CATALOG, Library, MiB, Redirect, check_source, digest, fetch_part, private_dir
from reflow.plan import Workload, local_plan
from research import gpu_inputs as inputs
from research.measure import identity
from research.nvidia import tokenizer_identity
from research.protocols import require
from tools.offline_codex import isolation
from tools.prepare_models import prepare

INDEX = "model.safetensors.index.json"
INDEX_SHA = "d8a08838a613b025eb7952ed9db11696213e57e76a375661ef5c12f9dd5dcf4e"
MTP_NAMES = "8cadbfe029ec03d26d19a94845830662c4220caa1b9293ab908b76099355217e"
VISION_PROJECTION = "model.visual.patch_embed.proj.weight"


def download(url, path, limit, expected=None):
    for attempt in range(3):
        try:
            opener = build_opener(Redirect()).open if expected is None else urlopen
            with opener(url, timeout=90) as src:
                if not expected:
                    check_source(src.geturl())
                payload = src.read(limit+1)
                require(src.status==200 and 0<len(payload)<=limit, "unexpected file response")
            break
        except (OSError,EOFError):
            if attempt==2:
                raise
            time.sleep(2**attempt)
    with path.open("xb") as out:
        out.write(payload)
    if expected:
        require(digest(path)==expected,"source digest changed")


def stage(root):
    root.mkdir(mode=0o700)
    spec = CATALOG[inputs.MODEL]
    # Include the projector, pinned input assets and source files in the capacity check.
    plan = local_plan(dict(spec,max_bytes=spec["max_bytes"]+256*MiB),Workload(4096,4),
                      "cpu",root,download=True)
    print("CPU preparation estimate",json.dumps(plan,sort_keys=True),flush=True)
    require(plan["fit"]=="likely","insufficient measured headroom")
    prepare(private_dir(root/"profile"), inputs.MODEL, 4096, 4)
    part = root/"projector.part"
    for attempt in range(3):
        try:
            fetch_part(part,dict(url=spec["url"].rsplit("/",1)[0]+"/mmproj-BF16.gguf",
                                 sha256=inputs.PROJECTOR,max_bytes=210*MiB))
            break
        except (OSError,EOFError):
            if attempt==2:
                raise
            time.sleep(2**attempt)
    part.rename(root/"mmproj-BF16.gguf")
    tok = private_dir(root/"tokenizer")
    for name in (*inputs.TOKENIZER,INDEX):
        download(f"https://huggingface.co/Qwen/Qwen3.5-0.8B/resolve/{inputs.QWEN}/{name}",
                 (root if name==INDEX else tok)/name, 16*MiB)
    require(tokenizer_identity(tok)==inputs.TOKENIZER_SHA and digest(root/INDEX)==INDEX_SHA,
            "publisher assets changed")
    for rel,want in inputs.SOURCES.items():
        repo,sha = (("vllm",inputs.CORE) if rel.startswith("vllm/") else
                    ("vllm-gguf-plugin",inputs.PLUGIN))
        path = root/"sources"/rel
        path.parent.mkdir(parents=True,exist_ok=True)
        download(f"https://raw.githubusercontent.com/vllm-project/{repo}/{sha}/{rel}",path,MiB,want)


def reconcile(text, vision, index):
    names = set(index)
    targets = set(text.values()) | set(vision.values())
    return dict(source_names=len(names),matched=len(targets & names),
                missing=sorted(names-targets),unexpected=sorted(targets-names))


def verify_layout(diff, vision, index):
    # The original checkpoint contains a draft head. The GGUF backbone is used
    # without speculative decoding. Do not ignore an arbitrary missing prefix.
    draft = sorted(n for n in index if n.startswith("mtp."))
    require(len(draft)==15 and identity(draft)==MTP_NAMES and diff["missing"]==draft,
            "changed draft head or missing base weights")
    # The adapter stacks two input slices on axis 2. Require both and only both.
    slices = sorted(k for k in vision.values() if k.startswith(VISION_PROJECTION))
    require(slices==[VISION_PROJECTION,VISION_PROJECTION+".1"]
            and diff["unexpected"]==slices[1:] and diff["matched"]==len(index)-len(draft),
            "unexpected tensor or incomplete temporal projection")
    return dict(draft_names=identity(draft),draft_omitted=len(draft),projection_slices=len(slices))


def verify(root):
    require(isolation() and os.geteuid()!=0,"use an unprivileged network namespace with only loopback")
    weights = Library(root/"profile").path(inputs.MODEL)
    tokenizer = root/"tokenizer"
    source = inputs.sources(root/"sources")
    tokenizer_hash = tokenizer_identity(tokenizer)
    require(tokenizer_hash==inputs.TOKENIZER_SHA and digest(root/INDEX)==INDEX_SHA,
            "publisher assets changed")
    text,vision = inputs.check(weights,root/"mmproj-BF16.gguf",tokenizer,source)
    index = strict_json((root/INDEX).read_bytes())["weight_map"]
    result = reconcile(text,vision,index)
    evidence = dict(**inputs.pins(text,vision),weights=digest(weights),tokenizer=tokenizer_hash,
                    qwen_revision=inputs.QWEN,index_sha256=digest(root/INDEX),gpu_measured=False,
                    matched=result["matched"],source_names=result["source_names"],
                    missing=len(result["missing"]),unexpected=len(result["unexpected"]))
    print("TENSOR_MAP",json.dumps(evidence,sort_keys=True),flush=True)
    layout = verify_layout(result,vision,index)
    require(isolation(),"network changed during check")
    print("VERIFIED_LAYOUT",json.dumps(layout,sort_keys=True))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--prepare",action="store_true")
    parser.add_argument("--accept-license",choices=["Apache-2.0"])
    args = parser.parse_args()
    if args.prepare:
        if not args.accept_license:
            parser.error("online preparation requires --accept-license Apache-2.0 for the public model assets")
        stage(args.directory)
    else:
        verify(args.directory)
