"""Static checks of two other loader paths. No model code, vendor imports or downloads."""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import textwrap

from reflow.models import CATALOG, digest
from research.gpu_inputs import MODEL, TOKENIZER_SHA
from research.protocols import require

# Exact source bytes at the links in research/NVIDIA.md.
PINS = {
    "sglang/python/sglang/srt/model_loader/loader.py": "815da793d3592cbbe0798af47005d28e5d1a8ce4514b4f9ea0691f091483ccb6",
    "sglang/python/sglang/srt/model_loader/gguf_name_maps.py": "281feaa82e79d805d58ba68ed6dbe6287db3515300ab3cbdd8e397cd44bdcdb9",
    "llama.cpp/gguf-py/gguf/constants.py": "baf2b8b1d6aa038eaa7ad2c318e7926b01ca41d2a24bf118837ecaef492b61b3",
    "TensorRT-LLM/tensorrt_llm/checkpoint_format.py": "e67b03ca603944d654c71ab24be8eb6bc93a12a5a1e8d022b6f2c9cb73e9d820",
    "TensorRT-LLM/tensorrt_llm/llmapi/llm_args.py": "808e1a23031022f7d02091ec2f6c19de65291fa05c3986f46acef0caf6db485a"
}


def inspect(root):
    def lines(name,start,end):
        path=root/name
        require(digest(path)==PINS[name],"unrecognized source "+name)
        return textwrap.dedent("\n".join(path.read_text(encoding="utf-8").splitlines()[start-1:end]))
    loader,builders,names,formats,options=PINS
    model_types=("qwen3_5","qwen3_5_text")
    src=lines(loader,3300,3319)
    require("GGUF_HF_NAME_MAP_BUILDERS.get(model_type)" in src and
            "for key, value in gguf.MODEL_ARCH_NAMES.items()" in src and
            "if value == model_type:" in src and "raise RuntimeError" in src,"different SGLang lookup")
    remaps={}
    for test in ast.walk(ast.parse(src)):
        if isinstance(test,ast.If) and ast.unparse(test.test).startswith("model_type == "):
            [assignment]=test.body
            remaps[ast.literal_eval(test.test.comparators[0])]=ast.literal_eval(assignment.value)
    custom=ast.parse(lines(builders,70,72)).body[0].value
    custom_keys=sorted(map(ast.literal_eval,custom.keys))
    known=ast.parse(lines(names,1649,1835)).body[0].value
    labels={k.attr:ast.literal_eval(v) for k,v in zip(known.keys,known.values,strict=True)}
    require(labels["QWEN35"]=="qwen35","changed GGUF architecture")
    matches={k:dict(custom_builder=k in custom_keys,lookup=remaps.get(k,k),
                    recognized=remaps.get(k,k) in labels.values()) for k in model_types}
    enum=ast.parse(lines(formats,7,13)).body[0]
    values=[ast.literal_eval(x.value) for x in enum.body if isinstance(x,ast.Assign)]
    require(enum.name=="CheckpointFormat" and values and "register_checkpoint_loader" in lines(options,9815,9826),
            "changed checkpoint format")
    return dict(model=MODEL,tokenizer=TOKENIZER_SHA,weights=CATALOG[MODEL]["sha256"],gpu_measured=False,
                runtime_attempted=False,sglang=dict(gguf=labels["QWEN35"],model_types=matches),
                tensorrt_llm=dict(formats=values,gguf_in_enum=any("gguf" in v.lower() for v in values),
                                 custom_registration=True))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_root",type=Path)
    args=parser.parse_args()
    print(json.dumps(inspect(args.source_root),indent=2,sort_keys=True))
