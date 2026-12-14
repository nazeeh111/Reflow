"""Device-independent checks for one Qwen3.5 vLLM comparison. Never run downloaded model code."""
from __future__ import annotations

import ast
import hashlib
import json
from importlib import metadata
from pathlib import Path

from reflow.client import strict_json
from reflow.models import CATALOG, _gguf_directory, digest, inspect_gguf, regular
from .measure import identity
from .protocols import require

VLLM = "0.31.0"
CORE = "db9527a46873454610df6dbedf79a36d6bf1a7f6"
PLUGIN = "e2b8ad532b8b5ea175100202c30430c1d2b5e6a8"
QWEN = "2fc06364715b967f1860aea9cf38778875588b17"
MODEL = "qwen35-08b"
PROJECTOR = "d312c4d02fd46eea7a16e4f3bbb58840e6222209322ca1e33ca03247ad8935d6"
TOKENIZER_SHA = "0faa04270eb0bc16830a7af371d08cd8f8bf31bbc47a0b7c92dee856ddfc37fa"
PUBLISHER_TEMPLATE = "273d8e0e683b885071fb17e08d71e5f2a5ddfb5309756181681de4f5a1822d80"
MATCHED_TEMPLATE = "78a5f69fecd5d59b0917fc5ff2995f149678ab99d45a5035ae988bcf5b06dcbb"
REQUIRED = "Call at least one of the supplied tools to answer this request."
MAP_SHA = "d6240d416b2526212d144152937f3faaa284fc135fa42dabf1ae278c79b5a2fa"
ADAPTER = "vllm_gguf_plugin/weights_adapter/qwen3_5.py"
TOKENIZER = ("config.json", "tokenizer.json", "tokenizer_config.json", "chat_template.jinja",
             "preprocessor_config.json", "video_preprocessor_config.json", "merges.txt", "vocab.json")
# Match individual upstream files even if an older wheel has the same distribution version.
SOURCES = {
    "vllm/engine/arg_utils.py": "95be1adb96f55933f6a52260c8cb2181d04707401ca21d97c33108c5ab58f3ac",
    "vllm/transformers_utils/configs/qwen3_5.py": "62e352573fe4cc9819516f48d73209699df2c53480963d88c1882bcba45c422a",
    "vllm/transformers_utils/configs/qwen3_5_moe.py": "f1eb050e72c93c4e529c8e52d484816f2234aadf549f16a7cef96573fcc56116",
    "vllm/model_executor/models/utils.py": "7171b6347b3cbab213df299fa317094ac6c9b2b397daf6a2ec93ff3a152b0e75",
    "vllm/entrypoints/launchers/api_server/entry.py": "4f60dee4693159b79016c6a84f016eb0ade024433807ff393ea782a31bb9f7e4",
    "vllm/config/compilation.py": "9e005aee4e8d74b23636312e9c9be796d8fc3b43ce483937cf3795fcbcaf18e5",
    "vllm/tool_parsers/__init__.py": "dce4b4d6c68f3b3a0ec4ed6ae9dc5b07b55d1ce004530bc2d958a25170ff71a5",
    "vllm_gguf_plugin/loader.py": "8c80ecb5fadecf60c603274ceeb3cd84500a8c6f915ea52b86d307e4775f2b2f",
    "vllm_gguf_plugin/plugin.py": "f414bfc427b5e9142408bb1be23a71d23fb451327ff9182142f1aa5f91f05f1a",
    "vllm_gguf_plugin/weights_adapter/qwen3_5.py": "ed19007102c518a50e89a92fa2084c4034980f59aabd0881ce13df78df1fa2d5"
}



def trial_template(publisher):
    # The benchmark only sends plain first user turns and mandatory parallel
    # tool cases. Match the native required-call instruction in templates.rs.
    return ("{%- if tools -%}{%- set messages = [{'role':'system','content':"+
            json.dumps(REQUIRED)+"}] + messages -%}{%- endif -%}"+publisher)


def write_template(source, target):
    before=(source/"chat_template.jinja").read_bytes()
    require(hashlib.sha256(before).hexdigest()==PUBLISHER_TEMPLATE,"publisher template changed")
    prepared=trial_template(before.decode("utf-8")).encode("utf-8")
    require(hashlib.sha256(prepared).hexdigest()==MATCHED_TEMPLATE,"unverified comparator template")
    with target.open("xb") as out:
        out.write(prepared)
    require(digest(target)==MATCHED_TEMPLATE,"template write failed")


def sources(root=None):
    """Read reviewed Python sources as data. A source checkout can stand in for installed packages."""
    if root is None:
        packages = {p:metadata.distribution(p) for p in ("vllm","vllm-gguf-plugin")}
        require(packages["vllm"].version == VLLM, "vLLM version changed")
        require(any(e.group=="vllm.general_plugins" and e.name=="gguf"
                    and e.value=="vllm_gguf_plugin:register" for e in packages["vllm-gguf-plugin"].entry_points),
                "missing GGUF plugin entry point")
    for rel,sha in SOURCES.items():
        owner = "vllm" if rel.startswith("vllm/") else "vllm-gguf-plugin"
        p = root / rel if root is not None else Path(packages[owner].locate_file(rel))
        require(p.is_file() and digest(p)==sha, "source mismatch for "+rel)
        if rel==ADAPTER:
            adapter = p
    return adapter


def rules(path):
    """Extract literal dense text and vision rename tables without importing the plugin."""
    require(digest(path)==SOURCES[ADAPTER], "unverified tensor name adapter")
    tree = ast.parse(path.read_bytes())
    tables = {s.target.id:ast.literal_eval(s.value) for s in tree.body if isinstance(s,ast.AnnAssign)
              and isinstance(s.target,ast.Name) and s.target.id in ("QWEN35_ATTN_SUBSTR","QWEN35_DENSE_SUBSTR")}
    def fields(fn):
        node = next(s for s in tree.body if isinstance(s,ast.FunctionDef) and s.name==fn)
        return {k.arg:k.value for k in node.body[-1].value.keywords}
    text = fields("build_qwen35_text_mapper")["orig_to_new_prefix"]
    def prefix(n):
        if isinstance(n,ast.BinOp) and isinstance(n.op,ast.Add) and isinstance(n.left,ast.Name):
            require(n.left.id=="backbone_prefix", "unexpected text prefix")
            return "model.language_model." + ast.literal_eval(n.right)
        return ast.literal_eval(n)
    vision = fields("build_qwen35_vision_mapper")
    return {
        "text": (tables["QWEN35_ATTN_SUBSTR"] | tables["QWEN35_DENSE_SUBSTR"],
                 {ast.literal_eval(k):prefix(v) for k,v in zip(text.keys,text.values,strict=True)}),
        "vision": (ast.literal_eval(vision["orig_to_new_substr"]),ast.literal_eval(vision["orig_to_new_prefix"])),
    }


def map_names(names, rename):
    """Mirror the two populated stages of vLLM WeightsMapper for dense Qwen3.5."""
    substitutions,prefixes = rename
    mapping = {}
    for raw in sorted(names):
        name = raw
        for old,new in substitutions.items():
            name = name.replace(old,new,1)
        for old,new in prefixes.items():
            if name.startswith(old):
                name = name.replace(old,new,1)
        require(name != raw, "unmapped GGUF tensor")
        mapping[raw] = name
    require(mapping and len(set(mapping.values()))==len(mapping),"duplicate or missing mapped name")
    return mapping


def check(weights, projector, tokenizer, adapter):
    """The projector is a loader input only. These checks do not establish GPU residency."""
    for path,want in ((weights,CATALOG[MODEL]["sha256"]),(projector,PROJECTOR)):
        require(path.suffix==".gguf" and regular(path).st_size>0 and digest(path)==want,
                "wrong GGUF comparison input")
    require(inspect_gguf(weights)["architecture"]=="qwen35","incorrect text model")
    require({p.name for p in tokenizer.iterdir()}==set(TOKENIZER),"incomplete or unexpected tokenizer files")
    require(all(regular(tokenizer/k).st_size>0 for k in TOKENIZER),"empty tokenizer asset")
    config = strict_json((tokenizer/"config.json").read_bytes())
    require(config["model_type"]=="qwen3_5" and config["vision_config"]["temporal_patch_size"]==2
            and config["text_config"]["mtp_num_hidden_layers"]==1
            and config["text_config"]["model_type"]=="qwen3_5_text","unexpected model configuration")
    tables = rules(adapter)
    text = map_names(_gguf_directory(weights,{"qwen35"})[2],tables["text"])
    vision = map_names(_gguf_directory(projector,{"clip"})[2],tables["vision"])
    require(set(text.values()).isdisjoint(vision.values()),"ambiguous tensor ownership")
    require(identity([text,vision])==MAP_SHA, "different tensor map")
    return text,vision


def expected_pins():
    return dict(vllm_revision=CORE,plugin_revision=PLUGIN,sources=identity(SOURCES),projector=PROJECTOR,
                text_names=320,vision_names=154,tensor_map=MAP_SHA)


def pins(text,vision):
    return dict(vllm_revision=CORE,plugin_revision=PLUGIN,sources=identity(SOURCES),projector=PROJECTOR,
                text_names=len(text),vision_names=len(vision),tensor_map=identity([text,vision]))
