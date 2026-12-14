"""Additional matched-worker accounting on the two published 384-token jobs."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from reflow.client import strict_json
from reflow.protocols import require
from . import prefill, sampling

ROOT = Path(__file__).resolve().parents[1] / "evidence"


def recount(root=ROOT):
    def read(name):
        return strict_json((root/name).read_bytes())

    raw = [(root/f"serving/intermediate-{p}.jsonl").read_bytes() for p in "ab"]
    jobs = [list(map(strict_json, b.splitlines())) for b in raw]
    decision = prefill.compare(jobs, raw=raw, dispatch=read("qualification/intermediate-dispatch.json"),
                               records=read("qualification/intermediate-records.json"))
    require(decision == read("qualification/intermediate-decision.json"), "original decision changed")
    output = {}
    totals = {}
    max_dispatch = 0
    for rows in jobs:
        panel = rows[0]["configuration"]["panel"]
        summary = read(f"serving/intermediate-{panel}-summary.json")
        output[panel] = {}
        by_setting = {}
        for item in rows:
            if "draw" in item:
                tasks = sampling.workload(item["seed"], False)
            if "trial" not in item:
                continue
            trial = item["trial"]
            for phase in trial["phases"]:
                # This supplementary table is valid only for the complete, eligible jobs.
                label = phase["phase"]
                phase_summary = summary["metrics"][trial["name"]][label]
                require(phase_summary["eligible"] == 6 and phase_summary["correct"] == 48
                        and phase["eligible"] is True, "ineligible original phase")
                replay = sampling.score_phase(phase, tasks, False, True)
                max_dispatch = max(max_dispatch, *(r["dispatch_wait_ms"] for r in phase["rows"]))
                by_setting.setdefault((trial["name"], label), []).append(replay)
        for step in (256, 384, 512):
            output[panel][str(step)] = {}
            for phase in ("cold", "warm"):
                left, right = (by_setting[f"{engine}-{step}-c1-tauto", phase] for engine in ("unsampled", "reflow"))
                groups = prefill.by_family(left, right)
                comparison = summary["matched_workers"][str(step)][phase]
                require(sum(v["gained"] for v in groups.values()) == comparison["gained_credit"] and
                        sum(v["lost"] for v in groups.values()) == comparison["lost_credit"] and
                        sum(v["lost_correct"] for v in groups.values()) == comparison["lost_correct"] and
                        sum(v["after"]-v["before"] for v in groups.values()) == sum(comparison["delta"]),
                        "family totals disagree with matched workers")
                output[panel][str(step)][phase] = groups
                for family, obs in groups.items():
                    totals.setdefault(str(step), {}).setdefault(family, Counter()).update(obs)
    return dict(jobs=output, totals=totals, maximum_dispatch_delay_ms=max_dispatch, serving_gain=False)


if __name__ == "__main__":
    print(json.dumps(recount(), indent=2, sort_keys=True, allow_nan=False))
