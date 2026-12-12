"""Compare stock and the overlay on the same independent kernel-cache snapshot."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import platform
import shutil
import time

from reflow.models import Library, digest, private_dir
from tools.live import DIRECT_TUNING_SECONDS, cpu_name, server
from tools.offline_codex import isolation
from .direct_integrity import check_direct
from .measure import identity
from .paired import (Setup, analysis, jobs, new_workload, pair, CONTEXT, SLOTS, MAX_RSS,
                     MAX_DELAY, MAX_SAMPLE_GAP)


def snapshot(path):
    entries = []
    for f in sorted(path.rglob("*")):
        if f.is_symlink() or not (f.is_dir() or f.is_file()):
            raise ValueError("expected regular engine cache files")
        if not f.is_file():
            continue
        entries.append((f.relative_to(path).as_posix(), f.stat().st_size, digest(f)))
    if not entries or not sum(e[1] for e in entries):
        raise ValueError("empty kernel cache")
    return dict(count=len(entries), bytes=sum(e[1] for e in entries), sha256=identity(entries))


def copy_snapshot(source, dest, expected):
    if dest.exists() or snapshot(source) != expected:
        raise ValueError("kernel snapshot drift or stale destination")
    shutil.copytree(source, dest, symlinks=True)
    if snapshot(dest) != expected:
        raise ValueError("copied calibration changed")
    return dest


def exclude(path):
    used = set()
    for line in path.read_text().splitlines():
        record = json.loads(line)
        for task in record.get("jobs", []):
            used.add(identity(task["body"]))
    return used


def experiment(name, home, output, *, no_reuse=False):
    if not isolation():
        raise ValueError("isolated Linux namespace required")
    home = private_dir(home.resolve())
    info = Library(home).load(name)
    if info["engine"] != "magnitude":
        raise ValueError("requires Magnitude GGUF")
    prior = Path("evidence/serving/paired.jsonl")
    used = exclude(prior)
    prior_frozen = prior.with_name("frozen.jsonl")
    if no_reuse:
        used.update(exclude(prior_frozen))
    binaries = [Path("build/stock-magnitude-engine"), Path("reflow/bin/reflow-engine")]
    arms = [Setup(mode, 256, 1, None) for mode in ("stock", "reflow")]
    config = dict(version=3 if no_reuse else 2, prompt_reuse=not no_reuse,
                  prior_frozen=digest(prior_frozen) if no_reuse else None,
                  pin=json.loads(Path("runtime/lock.json").read_text())["magnitude"]["commit"],
                  weights=info["sha256"], binary_hashes=[digest(b) for b in binaries],
                  revision=os.environ.get("REFLOW_REVISION"), model=name, vram=None,
                  hardware=cpu_name(), cpus=os.cpu_count(), kernel=platform.release(),
                  context=CONTEXT, arrivals_per_wave=SLOTS, max_rss=MAX_RSS, max_delay=MAX_DELAY,
                  max_rss_gap=MAX_SAMPLE_GAP, tuning_budget_s=DIRECT_TUNING_SECONDS, rounds=5,
                  kernel_cache="fresh verified copy of one stock snapshot before every invocation",
                  filesystem="uncontrolled", prior=digest(prior), excluded_bodies=len(used),
                  configurations=[asdict(arm) for arm in arms],
                  source={str(path): digest(path) for path in map(Path, (
                      "research/frozen.py", "research/paired.py", "research/nvidia.py", "tools/live.py",
                      "research/direct_integrity.py", "research/memory.py", "reflow/engine.py",
                      "reflow/client.py", "research/measure.py", "research/protocols.py", "reflow/protocols.py"))})
    root = home / "frozen"
    root.mkdir(mode=0o700)
    master = private_dir(root / "master")
    with output.open("x") as ledger:
        def emit(row):
            print(json.dumps(row, separators=(",", ":"), allow_nan=False), file=ledger, flush=True)
        emit(dict(configuration=config, id=identity(config)))
        os.fsync(ledger.fileno())
        started = time.perf_counter()
        with server(home, name, "stock", CONTEXT, 1, 256, tuning=DIRECT_TUNING_SECONDS,
                    exact_cache=master) as (_, _, _, readiness):
            pass
        original = snapshot(master)
        finalists = [arm.name for arm in arms]
        emit(dict(finalists=finalists, tuning_seconds=time.perf_counter()-started,
                  cache=original, master_readiness_s=readiness, comparisons={"fixed": finalists}))
        os.fsync(ledger.fileno())
        copies = 0
        def clone():
            nonlocal copies
            copies += 1
            return copy_snapshot(master, root / str(copies), original)

        for arm in arms:
            check = check_direct(home, name, arm, CONTEXT, cache_factory=clone)
            emit(check)
            if not check["passed"]:
                raise RuntimeError("failed cancellation integrity, no timed comparisons")
        for index in range(config["rounds"]):
            seed, work = new_workload(name, used)
            if no_reuse:
                # Test disjointness with the original request before flipping
                # its cache flag. Changing just a flag cannot create new work.
                work = jobs(seed, name, reuse=False)
            emit(dict(held_out=seed, jobs=work))
            for arm in arms[::(-1 if index % 2 else 1)]:
                copy_start = time.perf_counter()
                cache = clone()
                copy_s = time.perf_counter()-copy_start
                trial = pair(home, name, arm, work, "test", index, exact_cache=cache)
                trial.update(snapshot_before=original, copy_s=copy_s, snapshot_after=snapshot(cache))
                emit(trial)
                print("test", index, arm.name, [p["credited"] for p in trial["phases"]], flush=True)
        emit(dict(verified_end=isolation() and Library(home).load(name)["sha256"] == config["weights"]
                  and list(map(digest, binaries)) == config["binary_hashes"] and snapshot(master) == original))
    records = list(map(json.loads, output.read_text().splitlines()))
    report = analysis(records)
    output.with_suffix(".summary.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parse = argparse.ArgumentParser(description=__doc__)
    parse.add_argument("name")
    parse.add_argument("--home", type=Path, required=True)
    parse.add_argument("--output", type=Path, required=True)
    parse.add_argument("--no-reuse", action="store_true")
    options = parse.parse_args()
    experiment(options.name, options.home, options.output, no_reuse=options.no_reuse)
