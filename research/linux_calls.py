"""Independent Linux repetition of the two-call instruction test on the failed installer."""
from __future__ import annotations

import argparse
from functools import lru_cache
import os
from pathlib import Path
import sys

from reflow.client import strict_json
from reflow.protocols import require
from tools.live import cpu_name
from . import repeat_calls as repeat
from .measure import identity

FILES={"linux":("linux-amd64.deb","5b12eb4cde528da13115d317fb2daede1459bbc940790fd2fa0edc3e8f59e32f")}
WORKERS={"linux":"eaf95385f8f8edd141a0f5157cfd223534be36c18e905e510a4fcf0f6abcc10f"}
SPEC=dict(repeat.SPEC,build=49253353727,installer=FILES["linux"][1],system="linux",
          desktop=False,study="linux-repeat",paired_systems=False)
PREVIOUS=3873129941932654358


@lru_cache(maxsize=1)
def exclusions():
    used=set(repeat.exclusions())
    for panel in "ab":
        for item,_ in repeat.all_cases(PREVIOUS,panel):
            used.add((item["function"],tuple(item["expected"])))
    require(len(used)==297,"prior tuple list changed")
    return frozenset(used)


def jobs(seed,panel):
    yield from repeat.all_cases(seed,panel,exclude=exclusions,first_value=100)


class Run(repeat.first.Run):
    def __init__(self,path,panel,seed):
        self.file=path.open("x",encoding="ascii",newline="\n")
        self.cfg=dict(SPEC,panel=panel,revision=os.environ["GITHUB_SHA"],hardware=cpu_name(),
                      cpus=os.cpu_count(),worker=WORKERS[sys.platform],device="cpu",
                      exclusions=identity(sorted(exclusions())))
        self.emit(dict(configuration=self.cfg,id=identity(self.cfg)))
        self.emit(dict(seed=seed))
        self.jobs=list(jobs(seed,panel))

    def __call__(self,port,key,state,when):
        require(state.get("repeat_hint") is False,"pre-existing hint would invalidate the baseline")
        super().__call__(port,key,state,when)


def grade(data):
    cfg=data[0]["configuration"]
    require(cfg["hardware"] and cfg["hardware"]!="unknown" and cfg["system"]=="linux"
            and cfg["panel"] in ("a","b"),"unexpected platform")
    return repeat.grade(data,spec=SPEC,generate=jobs,exclude=exclusions,workers=WORKERS)


def compare(panels):
    require(len(panels)==2 and {d[0]["configuration"]["panel"] for d in panels}=={"a","b"}
            and len({d[1]["seed"] for d in panels})==1
            and len({d[0]["configuration"]["revision"] for d in panels})==1,"unmatched Linux panels")
    reports=list(map(grade,panels))
    return dict(credited=all(p["panel_pass"] for p in reports),
                compatibility=all(p["quality_pass"] and p["eligible"] for p in reports),
                serving_gain=False)


if __name__=="__main__":
    import json
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path,nargs="+")
    p.add_argument("--panel",choices=("a","b"))
    args=p.parse_args()
    if args.panel:
        require(sys.platform=="linux" and os.environ.get("GITHUB_ACTIONS")=="true"
                and os.environ.get("REFLOW_RUNNER_TYPE")=="github-hosted" and len(args.ledger)==1,
                "requires a disposable Linux worker")
        repeat.pilot.main(Run(args.ledger[0],args.panel,int(os.environ["SHARED_DRAW"])),files=FILES)
    sets=[list(map(strict_json,path.read_bytes().splitlines())) for path in args.ledger]
    report=grade(sets[0]) if len(sets)==1 else compare(sets)
    print(json.dumps(report,indent=2,sort_keys=True))
