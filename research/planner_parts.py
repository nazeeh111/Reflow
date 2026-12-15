"""Post-hoc timing breakdown for the two archived explicit-decoding studies."""
from __future__ import annotations

import json
from pathlib import Path
import statistics

from reflow.client import strict_json
from reflow.protocols import require
from . import agent_steps as steps, greedy, receipts
from .measure import paired_interval

ROOT=Path(__file__).resolve().parents[1]/"evidence"


def parts(row):
    first,second=row["calls"]
    wall=row["reading"]["elapsed_s"]*1000
    return dict(task=wall,queue=first["queue_ms"],first_delta=first["first_ms"]-first["queue_ms"],
                remaining_first=first["terminal_ms"]-first["first_ms"],second=second["terminal_ms"],
                residual=wall-first["terminal_ms"]-second["terminal_ms"])


def breakdown(rows):
    """Require exactly two calls. Keep each launch triple together in resampling."""
    report=steps.score(rows)
    require(rows[0]["configuration"]["study"]==greedy.STUDY and "stopped" not in report
            and all(m["correct"]==m["eligible"]==18 for m in report["metrics"].values()),
            "specific complete cohort required")
    pairs={}
    for row in rows:
        if "task" in row:
            i,cap,n=row["task"]
            require(len(row["calls"])==2 and greedy.confirmed(row),"unobserved calls")
            pairs.setdefault((i,n),{})[cap]=row
    differences={}
    equal_second_input=equal_second_wire=0
    for key,pair in pairs.items():
        left,right=pair[256],pair[512]
        a,b=left["calls"],right["calls"]
        require(a[0]["wire"]==b[0]["wire"] and all(a[0][k]==b[0][k] for k in
                ("tools_hash","input_hash","input_tokens","cached_tokens","output_tokens")),
                "different first call")
        require(all(a[1][k]==b[1][k] for k in ("cached_tokens","output_tokens","tools_hash")),
                "different second call cache count, output count or tools")
        equal_second_input+=a[1]["input_tokens"]==b[1]["input_tokens"]
        equal_second_wire+=a[1]["wire"]==b[1]["wire"]
        before,after=parts(left),parts(right)
        differences[key]={k:after[k]-v for k,v in before.items()}
    metrics={}
    for field in differences[0,0]:
        deltas=[r[field] for r in differences.values()]
        group=[statistics.mean(differences[i,n][field] for n in range(3)) for i in range(6)]
        metrics[field]=dict(change_ms=statistics.mean(deltas),earlier=sum(x<0 for x in deltas),
                            first=statistics.mean(differences[i,0][field] for i in range(6)),
                            warm=statistics.mean(differences[i,n][field] for i in range(6) for n in (1,2)),
                            interval_ms=paired_interval(group))
    # The original 60 s warm deadline remains the only decision criterion.
    warm={str(seconds):[sum(t[cap]["reading"]["elapsed_s"]<=seconds for (_,n),t in pairs.items() if n)
                        for cap in steps.STEPS] for seconds in (59,60,61,63)}
    return dict(panel=report["panel"],pairs=len(pairs),second_prompt_count_matches=equal_second_input,
                second_wire_matches=equal_second_wire,metrics=metrics,warm_sensitivity=warm,
                exploratory=True,serving_gain=False,change_default=False)


def observed(root=ROOT):
    group=greedy.STUDY
    dispatch,proof=[strict_json((root/"qualification"/f"{group}-{name}.json").read_bytes())
                    for name in ("dispatch","records")]
    require(proof["revision"]==receipts.ARCHIVES[group][0],"wrong original source")
    raw=[(root/"agent"/f"{group}-{p}.jsonl").read_bytes() for p in "ab"]
    data=[list(map(strict_json,body.splitlines())) for body in raw]
    steps.compare(data,raw=raw,dispatch=dispatch,records=proof)
    return list(map(breakdown,data))


if __name__=="__main__":
    print(json.dumps(observed(),sort_keys=True,indent=2,allow_nan=False))
