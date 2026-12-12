"""Measure two application admission limits and a separate local fit check."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import asdict
import json
import os
from pathlib import Path
import platform
import secrets
import time

from reflow.client import calibrate, status_at
from reflow.cli import describe
from reflow.models import Library
from reflow.plan import Workload
from research.paired import RSS, phase, jobs
from research.measure import distribution, identity, Pulse
from tools.live import cpu_name, server
from tools.offline_codex import isolation


def account(batch, first, last):
    counts = {k: last["counters"][k]-first["counters"][k] for k in ("rejected","cancelled")}
    rows = batch["rows"]
    admitted = [r["server_queue_ms"] for r in rows if r["status"] == "complete"]
    if (first["session"] != last["session"] or counts["rejected"] != batch["rejected"]
            or not admitted or any(t is None or t < 0 for t in admitted)
            or any(r["server_queue_ms"] is not None and r["server_queue_ms"] > r["e2e_ms"] + .1
                   for r in rows)):
        raise ValueError("unmatched admissions, identity or queue measurements")
    return dict(counter_delta=counts, admitted_queue_ms=distribution(admitted),
                rejected_e2e_ms=distribution(r["e2e_ms"] for r in rows if r["status"] == "rejected"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    for param in ("home", "output"):
        parser.add_argument("--"+param, required=True, type=Path)
    args = parser.parse_args()
    if not isolation():
        raise RuntimeError("isolated test only")
    home = args.home.resolve()
    info = Library(home).load(args.name)
    predicted = json.loads(args.output.with_name("download.jsonl").read_text().splitlines()[0])
    workload = Workload(4096, 2)
    if (predicted["workload"] != asdict(workload) or predicted["sha256"] != info["sha256"]
            or predicted["calibration"] is not None):
        raise ValueError("the pre-download prediction must cover the exact workload")
    tuning = 2 if info["engine"] == "magnitude" else None
    metadata = dict(model=args.name, hardware=cpu_name(), cpus=os.cpu_count(), kernel=platform.release(),
                    weight=info["sha256"], preflight=predicted, revision=os.environ.get("REFLOW_REVISION"),
                    device="cpu", vram=None, tuning_seconds=tuning, kernel_cache="shared across launches",
                    queues=[1,8], rounds=3)
    with args.output.open("x") as log:
        def emit(record):
            print(json.dumps(record, allow_nan=False, separators=(",",":")), file=log, flush=True)
        emit(dict(configuration=metadata, id=identity(metadata)))
        os.fsync(log.fileno())
        # Warm the kernel directory once. Record its cost, keeping these
        # calibration requests entirely outside serving score comparisons.
        samples = []
        start = time.perf_counter()
        with ExitStack() as setup:
            delay = setup.enter_context(Pulse())
            def monitor(pid):
                samples.append(setup.enter_context(RSS(pid)))
            with server(home, args.name, "product", workload.context, workload.concurrency,
                        tuning=tuning, on_started=monitor) as (port, key, pid, ready):
                state = status_at(port,key)
                report = calibrate(home, port, info, workload, "cpu", 3)
                restored = describe(home, args.name, workload, "cpu", tuning_seconds=tuning)
                if restored["calibration"] != report["timing"] or state["workload"] != asdict(workload):
                    raise ValueError("calibration identity lost")
                setup.close()
        peak = max(value for _,value in samples[0].values)
        emit(dict(calibration=report, ready_s=ready, total_preparation_s=time.perf_counter()-start,
                  startup_and_calibration_rss=peak, rss_coverage=samples[0].coverage(),
                  host_ms=distribution(delay.delay), estimate_minus_observed_bytes=predicted["ram_needed"]-peak))
        for i in range(metadata["rounds"]):
            seed = secrets.randbits(63)
            work = jobs(seed, args.name)
            for task in work:
                text = task["body"]["messages"][0]
                text["content"] = f"Queue check {seed}. " + text["content"]
            emit(dict(queue_seed=seed, jobs=work, index=i))
            for queue in metadata["queues"][::(-1 if i%2 else 1)]:
                with server(home, args.name, "product", workload.context, workload.concurrency,
                            tuning=tuning, queue=queue) as (port, key, pid, startup):
                    for state_name in ("cold","warm"):
                        before = status_at(port,key)
                        trial = phase(state_name, work, pid, port, key)
                        after = status_at(port,key)
                        emit(dict(queue=queue, index=i, workload=identity(work), startup_s=startup,
                                  worker=before["worker_sha256"], **trial, **account(trial, before, after)))
                        print("Queue", queue, i, state_name, "arrivals", trial["arrivals"],
                              "rejections", trial["rejected"], "credited", trial["credited"], flush=True)
        stable = isolation() and Library(home).load(args.name)["sha256"] == info["sha256"]
        emit(dict(verified_end=stable))
        if not stable:
            raise RuntimeError("unstable product test")


if __name__ == "__main__":
    main()
