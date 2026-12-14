"""Test whether changing prompt reuse changes a repeated answer on Apple CPU."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import platform
import re
import secrets
import subprocess
import tempfile
import time

from reflow import engine
from reflow.client import strict_json
from reflow.protocols import PATHS, require
from . import portable_routes as routes
from . import route_order
from .measure import Pulse, distribution, file_hash, identity
from .repeat_calls import covered

NAME = "q4local"
WORK = routes.Workload(4096, 2, 512)
SETTINGS = ("default", "plain")
SPEC = dict(name=NAME, weights=routes.MODEL, context=4096, slots=2, prefill=512,
            threads=[1, 4], offers=72, seconds=90, child_bytes=2 << 30, wake_ms=50,
            repeats=3, apis=list(PATHS), device="cpu", transport="handler")


def order():
    """Each API gets four fresh processes per round. Rotate which setting runs first."""
    modes = [("default", True), ("plain", False), ("plain", True), ("default", False)]
    for i in range(3):
        for j, api in enumerate(list(PATHS)[i:] + list(PATHS)[:i]):
            start = (i + 3 * j) % 4
            for setting, reuse in modes[start:] + modes[:start]:
                yield dict(round=i, api=api, setting=setting, reuse=reuse,
                           request=identity(route_order.query(api, NAME)))


def timings(log):
    """Retain only numeric fields in matched native slot timing lines."""
    pattern = re.compile(
        rb"slot print_timing: id +(\d+) \| task (\d+) \| +(prompt eval|eval|total) time"
        rb" = +(\d+[.]\d+) ms / +(\d+) tokens(?: \(|$)")
    found = [m.groups() for line in log if (m := pattern.search(line.rstrip()))]
    require(len(found) == 6, "need both complete native timings")
    result = []
    for start in (0, 3):
        a, b, c = found[start:start + 3]
        require(a[:2] == b[:2] == c[:2] and (a[2], b[2], c[2]) == (b"prompt eval", b"eval", b"total"),
                "mismatched native timing lines")
        result.append(dict(slot=int(a[0]), task=int(a[1]), prompt=int(a[4]), generated=int(b[4]),
                           total=int(c[4]), prompt_ms=float(a[3]), decode_ms=float(b[3]), total_ms=float(c[3])))
    check_timings(result)
    return result


def check_timings(values):
    require(len(values) == 2, "missing worker response")
    for v in values:
        require(set(v) == {"slot", "task", "prompt", "generated", "total", "prompt_ms", "decode_ms", "total_ms"}
                and all(type(v[k]) is int and v[k] >= 0 for k in ("slot", "task", "prompt", "generated", "total"))
                and v["slot"] < WORK.concurrency and 0 < v["prompt"] <= WORK.context
                and 0 < v["generated"] <= 128 and v["prompt"] + v["generated"] == v["total"]
                and all(type(v[k]) in (float, int) and 0 < v[k] < math.inf
                        for k in ("prompt_ms", "decode_ms", "total_ms"))
                and abs(v["prompt_ms"] + v["decode_ms"] - v["total_ms"]) <= .016,
                "inconsistent worker times or counts")
    require(values[0]["task"] < values[1]["task"], "missing or reordered timing")


def exercise(home, info, probe, options, case):
    import resource
    with ExitStack() as files:
        key = files.enter_context(tempfile.NamedTemporaryFile(dir=home, mode="w", encoding="ascii"))
        key.write(secrets.token_hex(32) + "\n")
        key.flush()
        cmd, env = engine.launch(home, info, WORK, "cpu", Path(key.name), 9527, **options)
        cmd[0] = str(probe)
        if case["setting"] == "plain":
            cmd.append("--no-repack")
        cmd.append("--cache-prompt" if case["reuse"] else "--no-cache-prompt")
        log = files.enter_context(tempfile.TemporaryFile(dir=home))
        with Pulse() as timer:
            started = time.monotonic()
            with subprocess.Popen(cmd, cwd=home, env=env, bufsize=0, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=log) as proc:
                try:
                    stream = routes.Stream(proc)
                    require(stream.read() == b"READY\n", "worker failed to start")
                    ready = time.monotonic() - started
                    answers = []
                    previous = started
                    for i in range(2):
                        reply = route_order.measure(stream, case["api"], NAME, i)
                        end = time.monotonic()
                        answers.append(dict(reply, elapsed_s=end - previous))
                        previous = end
                    proc.stdin.close()
                    require(proc.wait(timeout=45) == 0, "failed worker shutdown")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            wall = time.monotonic() - started
        log.seek(0)
        return dict(case=case, ready_s=ready, answers=answers, worker=timings(log), wall_s=wall,
                    peak_child=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                    wake_ms=distribution(timer.delay), wake_sum_ms=math.fsum(timer.delay))


def collect(home, probe, path):
    require(platform.system() == "Darwin" and platform.machine() == "arm64", "native Apple CPU required")
    info = routes.Library(home).load(NAME)
    options = dict(bin_dir=probe.parent / "reflow/bin", threads=1, batch_threads=4)
    model = routes.Library(home).path(NAME)
    require(info["engine"] == "llama" and info["sha256"] == routes.MODEL == file_hash(model), "wrong model")
    require(routes.describe(home, NAME, WORK, "cpu", **options)["fit"] == "likely", "insufficient headroom")
    def inputs():
        return dict(probe=file_hash(probe), weights=file_hash(model), driver=file_hash(__file__),
                    harness=file_hash(routes.__file__), scorer=file_hash(route_order.__file__),
                    cpp=file_hash(Path(routes.__file__).with_suffix(".cpp")))
    initial = inputs()
    with path.open("x", encoding="ascii", newline="\n") as ledger:
        def emit(row):
            print(json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False), file=ledger, flush=True)
            os.fsync(ledger.fileno())
        emit(dict(inputs=initial, configuration=SPEC, plan=identity(list(order()))))
        for k, case in enumerate(order()):
            try:
                emit(exercise(home, info, probe, options, case))
            except (OSError, ValueError, EOFError, RuntimeError, subprocess.SubprocessError) as exc:
                emit(dict(stopped=k, exception=type(exc).__name__, unscored=SPEC["offers"] - 2 * k))
                raise
        emit(dict(stable=initial == inputs()))


def readback(rows):
    """Compare like settings with reuse requested and disabled. Never infer a hit from a fast reply."""
    plan = list(order())
    require(len(rows) == 38 and rows[-1]["stable"] is True and identity(rows[0]["configuration"]) == identity(SPEC)
            and rows[0]["plan"] == identity(plan), "unexpected schedule or incomplete run")
    inputs = rows[0]["inputs"]
    require(set(inputs) == {"probe", "weights", "driver", "harness", "scorer", "cpp"}
            and all(re.fullmatch("[a-f0-9]{64}", d) for d in inputs.values())
            and inputs["weights"] == routes.MODEL, "wrong inputs")
    results = {}
    peak = 0
    for case, record in zip(plan, rows[1:-1], strict=True):
        require(identity(record["case"]) == identity(case) and len(record["answers"]) == 2,
                "missing or reordered pair")
        check_timings(record["worker"])
        ready, wall, high = record["ready_s"], record["wall_s"], record["peak_child"]
        require(type(high) is int and high > 0 and high >= peak and type(ready) in (int, float)
                and type(wall) in (int, float) and 0 < ready < wall < math.inf
                and sum(a["elapsed_s"] for a in record["answers"]) <= wall, "bad high water mark or timer")
        peak = high
        wake, delay = record["wake_ms"], record["wake_sum_ms"]
        eligible = (high <= SPEC["child_bytes"] and covered(wake, wall) and wake["p99"] <= SPEC["wake_ms"]
                    and type(delay) in (int, float) and wake["min"] * wake["n"] <= delay <= wake["max"] * wake["n"]
                    and abs(.05 * wake["n"] + delay / 1000 - wall) <= .05 + wake["max"] / 1000)
        for i, (reply, native) in enumerate(zip(record["answers"], record["worker"], strict=True)):
            call = reply["attempt"]
            require(reply["api"] == case["api"] and type(reply["repeat"]) is int and reply["repeat"] == i
                    and reply["request"] == call["request"] == case["request"]
                    and type(reply["elapsed_s"]) in (float, int) and type(call["elapsed_s"]) in (float, int)
                    and 0 < call["elapsed_s"] <= reply["elapsed_s"] - (ready if not i else 0) + .000001
                    and call["elapsed_s"] * 1000 + 1 >= native["total_ms"], "unmatched stream or timing")
            ok = route_order.correct(reply)
            require(reply["correct"] is ok and all(type(f) is bool for f in reply.get("expected_function", []))
                    and type(call["chunks"]) is type(call["events"]) is type(call["status"]) is int
                    and type(call["closed"]) is bool and call["chunks"] > 0, "wrong score or invalid stream")
            late = reply["elapsed_s"] > SPEC["seconds"]
            key = (case["setting"], case["reuse"], i)
            observation = dict(correct=ok, late=late, eligible=eligible, credit=eligible and ok and not late,
                               complete=not call["closed"] and call["status"] == 200 and call["events"] > 0
                                        and "error" not in reply,
                               first_only=reply.get("arguments") == [4] and reply.get("expected_function") == [True],
                               elapsed_s=reply["elapsed_s"], tokens=native["prompt"],
                               generated=native["generated"], prompt_ms=native["prompt_ms"])
            results.setdefault(key, {})[case["round"], case["api"]] = observation
    summary, matches = {}, {}
    for (setting, reuse, i), group in results.items():
        require(len(group) == 9, "unpaired control")
        name = "/".join((setting, "reuse" if reuse else "fresh", "repeat" if i else "first"))
        summary[name] = dict(offers=len(group),
            **{k: sum(v[k] for v in group.values())
               for k in ("correct", "credit", "complete", "first_only", "late", "eligible")},
            **{k: distribution(v[k] for v in group.values())
               for k in ("tokens", "generated", "elapsed_s", "prompt_ms")})
    for setting in SETTINGS:
        on, off = [results[setting, flag, 1] for flag in (True, False)]
        first, initial = [results[setting, flag, 0] for flag in (True, False)]
        same = [k for k in on if first[k]["tokens"] == initial[k]["tokens"] == off[k]["tokens"] > on[k]["tokens"]]
        matches[setting] = dict(pairs=len(on), reduced_prompt=len(same),
            first_correctness_differences=sum(first[k]["correct"] != initial[k]["correct"] for k in on),
            gained_correct=sum(on[k]["correct"] and not off[k]["correct"] for k in on),
            lost_correct=sum(off[k]["correct"] and not on[k]["correct"] for k in on),
            gained_credit=sum(on[k]["credit"] and not off[k]["credit"] for k in on),
            lost_credit=sum(off[k]["credit"] and not on[k]["credit"] for k in on))
    return dict(scores=summary, repeated=matches, peak_child=peak, offers=SPEC["offers"], distinct_questions=1,
                measured_gpu=False, change_default=False, serving_gain=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--home", type=Path)
    parser.add_argument("--probe", type=Path)
    args = parser.parse_args()
    if args.home or args.probe:
        require(args.home and args.probe, "both home and trusted native probe are required")
        collect(args.home.resolve(), args.probe.resolve(), args.ledger)
    print(json.dumps(readback(list(map(strict_json, args.ledger.read_bytes().splitlines()))), indent=2, sort_keys=True))
