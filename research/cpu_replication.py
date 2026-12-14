"""Draw two nonoverlapping panels for the unchanged fallback CPU instrument."""
import argparse
from itertools import combinations
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

from . import replay_cpu
from .analyze import analyze
from .measure import distribution, file_hash, identity
from .protocols import require

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = ("replay", "clean-mixed", "recheck", "candidate")
POLICIES = ("serial", "batched", "prefix", "chunked")
ROUNDS = 8
# Original release evidence predates the stricter CPU reader. Preserve the
# recorded analysis and recorder identities. Recheck all rows with today's
# reader, and only accept the historical plan with its two original files.
ARCHIVED_DRAW = "bdc40bb07c1c8d8ecbeec46d99883e96e790765c4a74a06329c07f3e80504ee1"
ARCHIVED_PANELS = ("07faa55d461b6007d569d55a14ab080dd14b877421af04c2ead47819373a9fca",
                   "6ca57c85d618d6156cf1e3b842fcedfb85d960d4b5e4a8a35201d95b1afa6333")


def mixes(seed):
    return [identity(replay_cpu.workload(seed + i)) for i in range(ROUNDS)]


def excluded(*, archive=False):
    prior = {identity(replay_cpu.workload(10))}
    for name in PREVIOUS:
        path = ROOT / f"evidence/mac/{name}.jsonl"
        for row in map(json.loads, path.read_bytes().splitlines()):
            if "workload" in row:
                require(row["id"] == identity(row["workload"]), "prior workload has changed")
                prior.add(row["id"])
    if not archive:
        for n, digest in enumerate(ARCHIVED_PANELS, 1):
            path = ROOT / f"evidence/mac/replication/panel-{n}.jsonl"
            require(file_hash(path) == digest, "changed prior panel")
            for row in map(json.loads, path.read_bytes().splitlines()):
                if "workload" in row:
                    require(row["id"] == identity(row["workload"]), "prior workload has changed")
                    prior.add(row["id"])
    return prior


def register(seen, seed):
    require(type(seed) is int and 0 <= seed < 2**63, "invalid panel seed")
    ids = mixes(seed)
    if len(set(ids)) != ROUNDS or seen.intersection(ids):
        return False
    seen.update(ids)
    return True


def settings():
    files = ("cpu_probe.cpp", "replay_cpu.py", "measure.py", "analyze.py", "cpu_replication.py")
    return dict(exclusions=sorted(excluded()), rounds=ROUNDS, arms=list(POLICIES),
                sources={name: file_hash(ROOT / "research" / name) for name in files},
                weights=replay_cpu.MODEL, threads=list(replay_cpu.THREADS["split"]),
                integrity_runs=3, limits={"rss_limit": 2 << 30, "delay_limit": 150})


def freeze(folder, probe, hardware):
    folder.mkdir(mode=0o700)
    plan = dict(settings=settings(), binary=file_hash(probe), hardware=hardware)
    path = folder / "draw.jsonl"
    with path.open("x", encoding="utf-8", newline="\n") as out:
        def save(obj):
            print(json.dumps(obj, sort_keys=True, allow_nan=False), file=out, flush=True)
            os.fsync(out.fileno())
        save({"plan": plan, "id": identity(plan)})
        seen = set(plan["settings"]["exclusions"])
        # No measured outcome enters selection. Save rejected seeds too.
        for panel in (1, 2):
            for _ in range(10000):
                seed = secrets.randbits(63)
                accepted = register(seen, seed)
                save(dict(panel=panel, seed=seed, accepted=accepted))
                if accepted:
                    break
            else:
                raise ValueError("no disjoint panel found")
    return read_draw(path)


def read_draw(path):
    header, *rows = map(json.loads, path.read_bytes().splitlines())
    plan = header["plan"]
    if file_hash(path) == ARCHIVED_DRAW:
        for n, expected in enumerate(ARCHIVED_PANELS, 1):
            require(file_hash(path.with_name(f"panel-{n}.jsonl")) == expected,
                    "historical draw requires both original ledgers")
        cfg = plan["settings"]
        require(cfg["exclusions"] == sorted(excluded(archive=True)), "prior exclusions changed")
    else:
        cfg = settings()
    require(identity(plan) == header["id"] and identity(plan["settings"]) == identity(cfg), "settings changed")
    seen = set(cfg["exclusions"])
    seeds = []
    for row in rows:
        require(row["panel"] == len(seeds)+1 <= 2, "wrong draw order")
        accepted = register(seen, row["seed"])
        require(row["accepted"] is accepted, "incorrect exclusion")
        if accepted:
            seeds.append(row["seed"])
    require(len(seeds) == 2, "missing panel")
    return plan, seeds


def verify(folder):
    plan, seeds = read_draw(folder / "draw.jsonl")
    panels = []
    first = None
    for n, seed in enumerate(seeds, 1):
        path = folder / f"panel-{n}.jsonl"
        records = list(map(json.loads, path.read_bytes().splitlines()))
        result = analyze(records)
        c = records[0]["configuration"]
        require(c["binary"] == plan["binary"] and c["host"] == plan["hardware"] and
                c["budgets"] == plan["settings"]["limits"] and c["weights"] == replay_cpu.MODEL and
                c["threads"] == {"split": list(replay_cpu.THREADS["split"])} and
                list(c["policies"]) == list(POLICIES) and
                all(c["policies"][k] == list(replay_cpu.POLICIES[k]) for k in POLICIES) and
                c["integrity_runs"] == 3 and c["seed_mode"] == "specified" and
                c["worker_slots"] == 2 and c["context"] == 512 and c["decoding"] == "greedy" and
                c["quantization"] == "Q4_K_M" and c["runtime_source"] == replay_cpu.RUNTIME and
                c["filesystem_cache"] == "uncontrolled" and c["timeout"] == 900 and c["images"] and
                (first is None or c == first), "unmatched CPU configuration")
        first = c
        require([r["seed"] for r in records if "workload" in r] == list(range(seed,seed+ROUNDS)),
                "unexpected workload")
        require(not result["interruptions"] and result["arrivals_including_interruption"] == 320,
                "incomplete panel")
        for r in records:
            if "integrity" in r:
                require(r["greedy_equal"] is True and r["fingerprint_equal"] is True, "bad integrity control")
        observations = [r for r in records if "summary" in r]
        # Compare every pair by task identity, regardless of finish order.
        groups = {}
        for r in observations:
            for task in r["rows"]:
                if task["status"] == "complete":
                    groups.setdefault((r["round"],r["phase"],task["name"]), []).append(task)
        common = differences = 0
        for group in groups.values():
            for a, b in combinations(group, 2):
                common += 1
                differences += int(any(a[k] != b[k] for k in ("output","ids","logits")))
        panels.append(dict(sha256=file_hash(path), compared=common, differences=differences,
                           load_1m=distribution(r["host_load"][0] for r in observations),
                           results=result))
    return dict(panels=panels, draw=file_hash(folder / "draw.jsonl"),
                distinct_new_mixes=2*ROUNDS, runtime_gain=False, hardware_payback=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--hardware")
    parser.add_argument("--backends", type=Path)
    args = parser.parse_args()
    flags = (args.probe, args.model, args.hardware, args.backends)
    if any(flags):
        if not all(flags):
            parser.error("new runs require --probe --model --hardware --backends")
        require(file_hash(args.model) == replay_cpu.MODEL, "weight mismatch")
        plan, seeds = freeze(args.folder, args.probe, args.hardware)
        for i, seed in enumerate(seeds, 1):
            require(file_hash(args.probe) == plan["binary"], "probe changed")
            subprocess.run([sys.executable, "-m", "research.replay_cpu",
                            "--model", str(args.model.resolve()), "--probe", str(args.probe.resolve()),
                            "--backends", str(args.backends.resolve()), "--hardware", args.hardware,
                            "--threads", "split", "--policies", *POLICIES, "--rounds", str(ROUNDS),
                            "--integrity-runs", "3", "--seed", str(seed), "--timeout", "900",
                            "--output", str(args.folder / f"panel-{i}.jsonl")],
                           stdout=sys.stderr, check=True)
    print(json.dumps(verify(args.folder), sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
