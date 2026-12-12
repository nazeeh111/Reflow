"""Resume a wholly interrupted process-cold / warm pair, preserving the original prefix.

No incomplete warm trial may be treated as a fresh warm one. An interrupted
pair is explicitly charged zero in the interruption ledger, separate from its
replacement. The merged ledger can only support descriptive results.
"""
import argparse
import json
import os
import platform
from pathlib import Path

from .measure import file_hash, identity
from .replay_cpu import MODEL, THREADS, POLICIES, Probe, images, trial, workload


def resume(args):
    raw = args.partial.read_bytes()
    if not raw.endswith(b"\n"):
        raise ValueError("torn record, preserve for manual inspection")
    records = [json.loads(line) for line in raw.splitlines()]
    meta = records[0]["configuration"]
    if (identity(meta) != records[0]["id"] or meta["version"] != 2 or meta["integrity_only"]
            or any("finished" in r for r in records)):
        raise ValueError("not an interrupted version 2 timing ledger")
    checks = [r for r in records if "integrity" in r]
    if len(checks) != meta["integrity_runs"] * len(meta["threads"]) or not all(r["integrity"] for r in checks):
        raise ValueError("integrity preconditions not met")
    for field, name in (("harness", "replay_cpu.py"), ("metrics", "measure.py"), ("probe_source", "cpu_probe.cpp")):
        if file_hash(Path(__file__).with_name(name)) != meta[field]:
            raise ValueError(f"{field} changed")
    if (file_hash(args.model) != MODEL or meta["weights"] != MODEL or file_hash(args.probe) != meta["binary"]
            or meta["os"] != platform.system() or meta["release"] != platform.release()
            or os.cpu_count() != meta["cores"]):
        raise ValueError("different host, model or instrument")
    for names, settings in (("threads", THREADS), ("policies", POLICIES)):
        if any(list(settings[k]) != v for k, v in meta[names].items()):
            raise ValueError("different policy settings")
    args.timeout = meta["timeout"]
    processes = [(i, *pair) for i, group in enumerate(meta["order"]) for pair in group]
    elapsed = [(r["round"], r["threads"], r["policy"], r["phase"]) for r in records if "summary" in r]
    expected = [(*a, phase) for a in processes for phase in ("cold", "warm")]
    if elapsed != expected[:len(elapsed)] or len(elapsed) >= len(expected):
        raise ValueError("not an ordered prefix of the recorded experiment")
    # A warm phase is never synthesized on a fresh worker. Preserve its
    # orphaned cold measurement separately, then repeat the entire pair.
    unpaired = None
    prefix = raw
    if len(elapsed) % 2:
        unpaired = records[-1]
        if unpaired.get("phase") != "cold":
            raise ValueError("unpaired phase is not a terminal cold record")
        prefix = b"".join(raw.splitlines(keepends=True)[:-1])
    pending = processes[len(elapsed)//2:]
    drawn = {r["round"]: r for r in records if "workload" in r}
    seed = drawn[0]["seed"]
    if any(r["seed"] != seed+i or workload(seed+i) != r["workload"] or
           r["id"] != identity(r["workload"]) for i, r in drawn.items()):
        raise ValueError("workload drift")
    discovery = Probe(args, pending[0][1])
    args.images = discovery.images
    discovery.close()
    if images(args.images) != meta["images"] or args.partial.read_bytes() != raw:
        raise ValueError("backend changed or source ledger still active")
    with args.output.open("xb") as out:
        def emit(item):
            out.write(json.dumps(item, separators=(",", ":"), allow_nan=False).encode()+b"\n")
            out.flush()
        out.write(prefix)
        first = pending[0]
        emit({"interruption": {"partial_sha256": file_hash(args.partial),
                               "complete_phases": len(elapsed), "next_pair": list(first),
                               "unpaired_cold": unpaired,
                               "interrupted_phase": "warm" if unpaired else "cold",
                               "reason": args.reason, "unobserved_arrivals": [
                                   {"name": t["name"], "status": "interrupted", "credited": 0,
                                    "latency_ms": None} for t in workload(seed+first[0])],
                               "gap_seconds": None, "promotion": False}})
        for i, threads, policy in pending:
            tasks = workload(seed+i)
            if i not in drawn:
                drawn[i] = {"seed": seed+i, "round": i, "workload": tasks, "id": identity(tasks)}
                emit(drawn[i])
            trial(args, threads, policy, tasks, emit, i, meta["budgets"])
        stable = (file_hash(args.model) == MODEL and file_hash(args.probe) == meta["binary"]
                  and images(args.images) == meta["images"])
        emit({"finished": True, "identities_stable": stable})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for field in ("model", "probe", "partial", "output"):
        ap.add_argument("--"+field, type=Path, required=True)
    ap.add_argument("--backends", required=True)
    ap.add_argument("--reason", required=True)
    resume(ap.parse_args())
