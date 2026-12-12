"""Test the calibrated gap floor and replay four timing perturbations without retuning."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path

from .measure import file_hash, identity
from .simulation import require
from .sim_check import LADDER
from .sim_study import ROOT, SOURCES, SCENARIOS, PROBES, grid, both, draws, grade, line
from .sim_summary import compare

DIR = ROOT/"evidence/simulation"
# Published p50 successive-token gaps, in microseconds, for two arrival patterns.
ONLINE = {6:(9000,9900),7:(9200,8700),8:(6500,6900)}
ARMS = (("reference","graphs"),("reference","fixed_joint"),("reference","adaptive"),
        ("pinned","large_adaptive"),("tight","large_adaptive"),("tight","small_adaptive"))
PAIRS = ((0,1),(1,2),(3,4),(4,5))


def timing_grid():
    base = SCENARIOS[0]
    eager = ONLINE[6]+ONLINE[7]
    graph = ONLINE[8]
    return [(base.eager,base.replay)]+[(a,b) for a in (min(eager),max(eager))
                                     for b in (min(graph),max(graph))]


def lower_bounds():
    cost = SCENARIOS[0]
    rows = []
    for rung,gaps in ONLINE.items():
        bound = cost.eager if rung!=8 else min(cost.eager,cost.replay)
        for workload,reported in zip(("random","shared"),gaps):
            rows.append(dict(rung=rung,traffic=workload,floor_us=bound,reported_median_us=reported,
                             below_even_with_rounding=reported+50<bound))
    return rows


def verified():
    receipt = json.loads((DIR/"receipt.json").read_bytes())
    ledger = DIR/"replays.jsonl"
    require(receipt["hardware"] is False and file_hash(ledger)==receipt["sha256"],"changed evidence")
    raw = ledger.read_bytes().splitlines()
    header = json.loads(raw[0])
    cfg = header["frozen"]
    require(header["sha256"]==identity(cfg)==receipt["frozen"] and cfg["revision"]==receipt["revision"]
            and cfg["sources"]=={name:file_hash(ROOT/name) for name in SOURCES},"source drift")
    by_seed = {}
    for part in raw[1:-1]:
        record = json.loads(part)
        if "seed" in record:
            seed = record["seed"]
            by_seed[seed] = {}
        elif (record["case"],record["policy"]) in ARMS:
            by_seed[seed][record["case"],record["policy"]] = part
    require(list(by_seed)==receipt["seeds"] and len(by_seed)==32
            and all(set(rows)==set(ARMS) for rows in by_seed.values()),"incomplete base")
    return receipt,cfg,by_seed


def run():
    receipt,cfg,raw = verified()
    conditions = {v.name:v for v in SCENARIOS}
    choices = {p.key:p for _,p in grid()}
    settings = []
    for case,family in ARMS:
        if case=="reference":
            settings.append(choices[cfg["profiles"][case]["picks"][family]])
        else:
            settings.append(PROBES[family])
    results = []
    seeds = receipt["seeds"]
    requests = [draws(s) for s in seeds]
    for index,(eager,replay) in enumerate(timing_grid()):
        row = dict(eager_us=eager,replay_us=replay,arms=[],comparisons={})
        series = {}
        for n,((case,family),policy) in enumerate(zip(ARMS,settings,strict=True)):
            cost = replace(conditions[case],eager=eager,replay=replay)
            record = dict(case=case,policy=family,setting=policy.key)
            totals = {"cold":Counter(),"warm":Counter()}
            digests = []
            for i,seed in enumerate(seeds):
                cold,warm = requests[i],requests[i^1]
                a,b = both(policy,cost,cold,warm)
                measured = dict(**record,cold=a,warm=b)
                if index==0:
                    require(line(measured).rstrip(b"\n")==raw[seed][case,family],"base replay changed")
                digests.append(identity(measured))
                for phase,stream,run_record in (("cold",cold,a),("warm",warm,b)):
                    tally = totals[phase]
                    tally.update(grade(run_record,stream,cost))
                    tally.update({k:run_record[k] for k in ("release_us","returned","capture_us","replay")})
                    tally["return_events"]+=int(run_record["returned"]>0)
                    floor = min(eager,replay) if run_record["replay"] else eager
                    require(all(int(v)>=floor for v in run_record["gaps"]),"impossible short gap")
                    series.setdefault((n,phase),[]).append((stream,run_record,cost))
            row["arms"].append(dict(**record,phases=totals,series_sha256=identity(digests)))
        for phase in ("cold","warm"):
            row["comparisons"][phase]={
                f"{left}_to_{right}":compare(series[left,phase],series[right,phase],slab=(left,right)==(3,4))
                for left,right in PAIRS}
        results.append(row)
        print("Reconstructed",eager,replay,flush=True)
    return dict(simulated=True,hardware_measurement=False,additional_independent_streams=0,
                original_ledger=receipt["sha256"],source=LADDER,gaps=lower_bounds(),replays=results)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output",type=Path,help="write a new file")
    mode.add_argument("--check",action="store_true",help="verify the published output byte for byte")
    args=parser.parse_args()
    buf=(json.dumps(run(),indent=2,sort_keys=True,allow_nan=False)+"\n").encode()
    if args.check:
        target=DIR/"sensitivity.json"
        require(target.read_bytes()==buf,"sensitivity results changed")
    else:
        target=args.output
        with target.open("xb") as f:
            f.write(buf)
    print(file_hash(target),target.name)
