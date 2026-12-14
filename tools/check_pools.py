"""Run pinned vLLM block accounting and Magnitude graph accounting on CPU."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace

from reflow.client import strict_json
from reflow.models import digest
from reflow.protocols import require
from research import gpu_inputs, pool_replay
from research.measure import identity
from . import build
from .offline_codex import isolation

ROOT=build.ROOT
EXE=ROOT/"work/graph-cost"
CUDA="inference/seismic/backends/cuda/src/graph_cost.rs"
MAG={CUDA:"d71017a98357a7a8d3269973bd42bde0fc6d4dd8dadd3abc05671ba3efe6cdae",
     "inference/seismic/compiler/src/graph_cost.rs":"3b409926c5d602501c5d6c8e4287c85e15e5798d00127584c01841cae7c940cc"}
VLLM={"vllm/v1/core/block_pool.py":"05c73052934a9d4664ccd5df562ce71011278d9a511932da102ef2efff00e934",
      "vllm/v1/core/kv_cache_utils.py":"1b20c836aece4982dd87f7e06e14f5ae07a1fc2636101074cfad11584b1a0dcf"}
CASES=("a_negative_term_is_refused","repeats_that_disagree_are_refused",
       "graph_pool_high_water_mark_never_shrinks_on_drop",
       "graph_pool_seeded_measured_cost_avoids_unmeasured_overcharge",
       "supplied_device_graph_cost_avoids_unmeasured_fallback")


def compile_tests():
    require(os.environ.get("RUNNER_KIND")=="github-hosted" and not EXE.exists(),"fresh disposable build required")
    require(subprocess.check_output(["rustc","--version"],text=True).startswith("rustc 1.91.1 "),"unexpected Rust")
    tree=build.checkout("magnitude",ROOT/"build/allocator-source",False)
    build.check_inputs(tree)
    require(all(digest(tree/k)==v for k,v in MAG.items()),"different graph pool")
    with (tree/CUDA).open("ab") as f:
        f.write((ROOT/"research/graph_accounting.rs").read_bytes())
    process=subprocess.run(["cargo","test","--no-run","--locked","--lib","-p","seismic-cuda",
                            "--message-format=json-render-diagnostics","-j","3"],
                           cwd=tree/"inference",stdout=subprocess.PIPE,check=True)
    rows=map(json.loads,process.stdout.splitlines())
    [exe]=[Path(r["executable"]) for r in rows if r["reason"]=="compiler-artifact" and
           r["target"]["name"]=="seismic_cuda" and r.get("executable") and r["profile"]["test"]]
    shutil.copy2(exe,EXE)


def verify():
    require(os.geteuid()!=0 and isolation() and os.environ.get("VLLM_PLUGINS")=="" and
            os.environ.get("HF_HUB_OFFLINE")=="1","offline and unprivileged execution required")
    dist=metadata.distribution("vllm")
    require(dist.version==gpu_inputs.VLLM+"+cpu" and metadata.version("torch")=="2.13.0+cpu","wrong CPU build")
    require(all(digest(Path(dist.locate_file(k)))==v for k,v in VLLM.items()),"different block manager")
    return digest(EXE)


def exercise_graphs(histories):
    for name in CASES:
        result=subprocess.check_output([EXE,"--exact","graph_cost::tests::"+name],text=True,timeout=60)
        require("1 passed; 0 failed" in result,"missing stock graph test")
    data="".join("new\n"+"".join(" ".join(map(str,row))+"\n" for row in group) for group in histories)
    result=subprocess.check_output([EXE,"--exact","graph_cost::reflow_pool_sequence","--nocapture"],
                                   text=True,input=data,timeout=90)
    require("1 passed; 0 failed" in result and
            result.count(f"REFLOW_POOL_MATCH {len(histories)} {sum(map(len,histories))}")==1,
            "incomplete native graph accounting")


def block_hashes(key):
    return [sha256(f"synthetic-{key[0]}-{n}".encode()).digest() for n in range(key[1])]


def publish(pool,blocks,key):
    size=pool_replay.sim.BLOCK
    require(len(blocks)==key[1],"invalid retained prefix")
    request=SimpleNamespace(block_hashes=block_hashes(key))
    pool.cache_full_blocks(request,blocks,0,len(blocks),size,0)
    for h,b in zip(request.block_hashes,blocks,strict=True):
        match=pool.get_cached_block(h,[0])
        require(match and match[0] is b and not pool.is_block_writable(b),"invalid cached block")


def refuse(pool,n):
    free=pool.get_num_free_blocks()
    try:
        pool.get_new_blocks(n)
    except ValueError:
        require(free<n and pool.get_num_free_blocks()==free,"refusal changed capacity")
    else:
        raise ValueError("over-allocation accepted")


def boundary(pool_type):
    """Exercise vLLM's own idle eviction separately from the imposed replay order."""
    p=pool_type(5,True,16)
    require(p.null_block.is_null and p.get_num_free_blocks()==4,"missing placeholder")
    pages=p.get_new_blocks(4)
    key=("probe",2)
    publish(p,pages[:2],key)
    p.touch(pages[:1])
    require(not p.reset_prefix_cache(),"live prefix reset")
    p.free_blocks(pages)
    free=p.get_num_free_blocks()
    require(free==3 and pages[0].ref_cnt==1 and not p.is_block_writable(pages[0]),"live alias exposed")
    refuse(p,4)
    # Do not touch the cached blocks while checking priority. A lookup alone
    # leaves the second block idle and available for later eviction.
    filled=p.get_new_blocks(2)
    first,second=block_hashes(key)
    require({b.block_id for b in filled}=={b.block_id for b in pages[2:]}
            and p.get_cached_block(first,[0])[0] is pages[0]
            and p.get_cached_block(second,[0])[0] is pages[1] and p.get_num_free_blocks()==1,
            "an idle prefix was evicted before uncached blocks")
    [tail]=p.get_new_blocks(1)
    require(tail is pages[1] and p.get_num_free_blocks()==0 and p.is_block_writable(tail),
            "the last idle page was not reusable")
    filled.append(tail)
    require(p.get_cached_block(first,[0])[0] is pages[0] and not p.get_cached_block(second,[0])
            and not p.get_cached_block(first,[1]),"incorrect partial eviction or group alias")
    p.free_blocks(filled+pages[:1])
    require(p.reset_prefix_cache() and not p.get_cached_block(first,[0])
            and p.get_num_free_blocks()==4,"pool did not drain")


def exercise_blocks(pool_type,ops):
    """Reserve a real owner for each group the external simulator retains."""
    (_,capacity,prime),*actions=ops
    p=pool_type(capacity+1,True,16)
    require(p.get_num_free_blocks()==capacity,"capacity includes null block")
    held={}
    leases={}
    free=capacity
    refs=Counter()
    for key in prime:
        held[key]=p.get_new_blocks(key[1])
        publish(p,held[key],key)
        free-=key[1]
    for op in actions:
        action,i=op[:2]
        if action=="wait":
            key=op[3]
            refuse(p,op[2]-(key[1] if key in held else 0))
        elif action=="fence":
            require(free==capacity-i,"incorrect launch inventory")
        elif action=="reserve":
            _,_,total,key,hit,victims=op
            for victim in victims:
                blocks=held.pop(victim)
                require(not refs[victim] and all(b.ref_cnt==1 for b in blocks),"live page eviction")
                p.evict_blocks({b.block_id for b in blocks})
                p.free_blocks(blocks)
                free+=len(blocks)
                require(all(not p.get_cached_block(h,[0]) for h in block_hashes(victim)),
                        "retired prefix retained")
            shared=held.get(key,[])
            require(len(shared)==hit,"hit count mismatch")
            if shared:
                for h,b in zip(block_hashes(key),shared,strict=True):
                    match=p.get_cached_block(h,[0])
                    require(match and match[0] is b,"stale or wrong prefix")
                refs[key]+=1
                p.touch(shared)
                require(all(b.ref_cnt==1+refs[key] and not p.is_block_writable(b) for b in shared),
                        "aliased KV reported writable")
            private=p.get_new_blocks(total-hit)
            free-=len(private)
            require(all(p.is_block_writable(b) for b in private),"non-private writable tail")
            leases[i]=(key,shared,private)
        else:
            require(action=="release","unknown action")
            key,shared,private=leases.pop(i)
            if shared:
                refs[key]-=1
                p.free_blocks(shared)
                require(all(b.ref_cnt==1+refs[key] and not p.is_block_writable(b) for b in shared),
                        "closing a reader invalidated a survivor")
            elif key and key not in held and not op[2]:
                held[key],private=private[:key[1]],private[key[1]:]
                publish(p,held[key],key)
            p.free_blocks(private)
            free+=len(private)
        require(p.get_num_free_blocks()==free,"block balance changed")
    require(not leases and not any(refs.values()),"leaked live work")
    for blocks in held.values():
        p.free_blocks(blocks)
    require(p.get_num_free_blocks()==capacity and p.reset_prefix_cache(),"cannot clear a drained pool")


def validated(data):
    expected,_=pool_replay.replay()
    require(re.fullmatch("[a-f0-9]{40}",data["revision"]) and type(data["run"]) is int and data["run"]>0
            and re.fullmatch("[a-f0-9]{64}",data["binary"]),"missing identity")
    require(identity(data)==identity(record(data["revision"],data["run"],data["binary"],expected,priority=True)),
            "different result")
    return expected


def record(sha,run,binary,results,*,priority=False):
    value=dict(revision=sha,run=run,binary=binary,vllm=gpu_inputs.CORE,cpu=gpu_inputs.VLLM+"+cpu",
                magnitude=build.LOCK["magnitude"]["commit"],sources=MAG|VLLM,upstream_tests=list(CASES),
                lock=digest(ROOT/"tools/renderer-requirements.txt"),
                rust=digest(ROOT/"research/graph_accounting.rs"),replay=results,
                partial_eviction=True,release_claim=False,measured_gpu=False)
    if priority:
        value.update(uncached_first=True,checker=digest(Path(__file__)))
    return value


def measure():
    binary=verify()
    from vllm.v1.core.block_pool import BlockPool
    boundary(BlockPool)
    result,graph_plan=pool_replay.replay(lambda ops: exercise_blocks(BlockPool,ops))
    exercise_graphs(graph_plan)
    require(verify()==binary,"binary changed")
    data=record(os.environ["REFLOW_REVISION"],int(os.environ["REFLOW_RUN"]),binary,result,priority=True)
    print(f"::notice::Compared {len(graph_plan)} graph histories and 512 block histories on CPU")
    (ROOT/"work/pools.json").write_text(json.dumps(data,sort_keys=True,indent=2)+"\n",encoding="ascii")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    group=ap.add_mutually_exclusive_group()
    group.add_argument("--build",action="store_true")
    group.add_argument("--verify",type=Path)
    opt=ap.parse_args()
    if opt.build:
        compile_tests()
    elif opt.verify:
        actual=strict_json(opt.verify.read_bytes())
        require(actual["revision"]==os.environ["GITHUB_SHA"] and actual["run"]==int(os.environ["GITHUB_RUN_ID"]),
                "wrong workflow")
        validated(actual)
    else:
        measure()
