"""Revisit the first failed sampling draw alone and in its original burst. Diagnostic only."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import time

from reflow.models import Library, digest, private_dir
from reflow.protocols import require
from tools.live import cpu_name, server
from tools.offline_codex import isolation
from .frozen import copy_snapshot, snapshot
from .measure import identity
from .paired import pair
from . import sampling as s

SEED=2685594352523877604
SOURCE="88dd54d1de805f5658e29a8ac08420e394b88f3a6b761cdb5c3398bfc26b9e00"
WORKERS=["d5bf12837f2ac3b8bb633158ad8eb942476e5518371d3cb5acf31fcb5a464dc3",
         "eaf95385f8f8edd141a0f5157cfd223534be36c18e905e510a4fcf0f6abcc10f"]
EMPTY=hashlib.sha256(b"").hexdigest()


def replay_cases():
    source=Path(__file__).resolve().parents[1]/"evidence/serving/sampling-b.jsonl"
    require(digest(source)==SOURCE,"changed measurement")
    data=s.read(source)
    original=s.draw(4,SEED)
    require(original==data[5+7*4],"different recorded request hashes")
    tasks=s.workload(SEED,False)
    require(tasks[0]["expected"]==71 and tasks[0]["body"]["cache_prompt"] is False
            and all(a["trial"]["workload_id"]==identity(tasks) for a in data[34:37]),
            "changed original workload")
    return tasks


def entries(root):
    # Use private in-memory names. Never export a path or any cache content.
    out={}
    for item in sorted(root.rglob("*")):
        require(not item.is_symlink() and (item.is_dir() or item.is_file()), "unexpected cache entry")
        if item.is_file():
            out[item.relative_to(root).as_posix()]=(item.stat().st_size,digest(item))
    return out


def manifest(items):
    return dict(count=len(items),bytes=sum(n for n,_ in items.values()),
                sha256=identity([(name,*record) for name,record in items.items()]))


def kind(name):
    path=Path(name)
    if path.name==".lock":
        return "store-lock"
    return "record-lock" if ".locks" in path.parts[:-1] else "other"


def changes(before,after):
    rows=[]
    for name in sorted(before.keys() | after.keys()):
        if before.get(name)!=after.get(name):
            rows.append(dict(path_hash=identity(name),kind=kind(name),before=before.get(name),after=after.get(name)))
    return dict(full=manifest(after),changes=rows)


def schedule():
    for i in range(3):
        for mixed in [bool(i%2),not bool(i%2)]:
            order=s.MODES[i:]+s.MODES[:i]
            for mode in order[::-1] if mixed else order:
                yield i,mixed,mode


def run(home,output):
    def verified():
        return (isolation() and os.geteuid()!=0 and Library(home).load(s.MODEL)["sha256"]==s.WEIGHTS
                and [digest(b) for b in s.BINS]==WORKERS)
    require(verified(),"wrong worker, weights or isolation")
    work=replay_cases()
    root=private_dir(home/"variance")
    base=private_dir(root/"original")
    with output.open("x",encoding="ascii",newline="\n") as f:
        def emit(row):
            print(json.dumps(row,separators=(",",":"),sort_keys=True,allow_nan=False),file=f,flush=True)
            os.fsync(f.fileno())
        cfg=dict(s.SPEC,revision=os.environ["REFLOW_REVISION"],study="variance",planned=162,
                 rounds=3,seed=SEED,binaries=WORKERS,hardware=cpu_name(),cpu_count=os.cpu_count(),
                 source=SOURCE,diagnostic=True,body=identity(work[0]["body"]))
        emit(dict(configuration=cfg,id=identity(cfg)))
        start=time.perf_counter()
        with server(home,s.MODEL,"default",s.CONTEXT,1,tuning=s.DIRECT_TUNING_SECONDS,exact_cache=base):
            pass
        initial=entries(base)
        original=snapshot(base)
        require(original==manifest(initial),"different cache inventories")
        emit(dict(calibrated=original,seconds=time.perf_counter()-start))
        for index,(i,mixed,mode) in enumerate(schedule()):
            cache=copy_snapshot(base,root/f"copy-{index}",original)
            tasks=work if mixed else work[:1]
            trial=pair(home,s.MODEL,s.arm(mode),tasks,"variance",index,exact_cache=cache)
            delta=changes(initial,entries(cache))
            require(snapshot(cache)==delta["full"],"unstable cache")
            emit(dict(round=i,mixed=mixed,mode=mode,trial=trial,final_cache=delta))
        emit(dict(verified_end=verified() and snapshot(base)==original))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("--home",type=Path,required=True)
    opts=p.parse_args()
    run(opts.home.resolve(),opts.output)
