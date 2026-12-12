"""Validate all four paired instruction jobs as one study, without pooling models."""
import argparse
import json
from pathlib import Path

from .protocols import require
from .tool_order import ARMS, FAMILIES, MODEL, PASSES, ROUNDS, analyze, requests, wire

PANELS = ((MODEL,"a"),(MODEL,"b"),(FAMILIES[1],"control"),(FAMILIES[2],"control"))


def compare(logs):
    groups = {}
    revision = build = None
    required_ok = True
    controls_ok = True
    observed = set()
    for rows in logs:
        stats = analyze(rows)
        cfg = rows[0]["configuration"]
        require(cfg.get("study")=="selection", "wrong study")
        role = cfg["model"],cfg["panel"]
        key = "/".join(role)
        require(role in PANELS and key not in groups, "unexpected or repeated panel")
        if revision is None:
            revision,build = cfg["revision"],cfg["pair"]
        require(revision==cfg["revision"] and build==cfg["pair"], "unmatched builds")
        auto_changes = 0
        for i in range(ROUNDS):
            tasks = requests(rows[1+3*i]["seed"],cfg["model"])
            signatures = {wire(j) for j in tasks}
            require(len(signatures)==18 and observed.isdisjoint(signatures), "repeated request")
            observed.update(signatures)
            x,y = rows[2+3*i:4+3*i]
            for a,b in zip(x["phases"],y["phases"],strict=True):
                for job,left,right in zip(tasks,a["rows"],b["rows"],strict=True):
                    if job[1]=="automatic":
                        def visible(item):
                            return [(v["lookup"],v["n"]) for v in item["calls"]]
                        auto_changes += int(visible(left)!=visible(right))
        lost = sum(g["lost"] for g in stats["groups"].values())
        lost_valid = sum(g["lost_correct"] for g in stats["groups"].values())
        require(stats["automatic_differences"]==auto_changes, "automatic calls differ from regrade")
        if role[0]==MODEL:
            required_ok &= stats["qualifies_in_this_job"]
        controls_ok &= stats["complete"] and not (lost or lost_valid or auto_changes)
        groups[key]=dict(host=cfg["host"],statistics=stats,automatic_differences=auto_changes,
                         lost=lost,lost_correct=lost_valid,
                         primary_per_pass={k:stats["groups"][k+"-mandatory-2"]["paired_95"] for k in PASSES})
    require(len(groups)==len(PANELS) and len(observed)==432, "missing panel")
    return dict(revision=revision,build=build,panels=groups,unique_bodies=len(observed),
                tested_arms=list(ARMS),primary_passed=required_ok,controls_passed=controls_ok,
                quality_criteria_met=required_ok and controls_ok,serving_gain=False,hardware_payback=None)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledgers",type=Path,nargs=4)
    opts=parser.parse_args()
    result=compare([list(map(json.loads,p.read_bytes().splitlines())) for p in opts.ledgers])
    print(json.dumps(result,indent=2,sort_keys=True))
