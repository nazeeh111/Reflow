"""Native Apple CPU cancellation with a second slot still decoding."""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import select
from pathlib import Path
import platform
import re
import secrets
import subprocess
import tempfile
import time

from reflow import engine
from reflow.client import sse, strict_json
from reflow.protocols import PATHS, decode, payload, require
from . import portable_routes as native
from .measure import Pulse, distribution, file_hash, identity
from .repeat_calls import covered

MODEL = "q4local"
WORK = native.Workload(4096, 2, 512)
PROMPTS = {
    "stop": "Count from one to one hundred in words.",
    "keep": "Write only the numbers 1 to 8, separated by commas and no other text.",
    "after": "Answer with the single digit 6 and no other text.",
}
SPEC = dict(backend="llama", device="cpu", transport="handlers", model=MODEL, weights=native.MODEL,
            context=4096, slots=2, prefill=512, threads=[1, 4], seconds=90, wake_ms=50,
            child_bytes=2 << 30, first_byte_wait_s=900, shutdown_s=120, rounds=3, requests=45, interruptions=9, reference_processes=18)
PATH = list(PATHS)


def plan():
    for i in range(SPEC["rounds"]):
        for j in range(3):
            api = PATH[(i+j) % 3]
            other = PATH[(i+j+1) % 3]
            for kind in (("keep", "after", "live") if (i+j) % 2 == 0 else ("live", "after", "keep")):
                yield dict(round=i, stop=api, keep=other, after=api, kind=kind)


def body(case, role):
    return payload(case[role], MODEL, PROMPTS[role])


def partial(event):
    """An emitted text token must precede the interruption on both streams."""
    require(isinstance(event, dict) and not event.get("error") and event.get("type") not in
            ("response.completed", "response.incomplete", "response.failed", "message_stop", "message_delta", "error")
            and all(c.get("finish_reason") is None for c in event.get("choices", [])), "late interruption")
    return bool(any((v.get("delta") or {}).get("content") for v in event.get("choices", []))
                or event.get("type") == "response.output_text.delta" and event.get("delta")
                or event.get("type") == "content_block_delta" and event["delta"].get("text"))


class Reader:
    """One response owns one channel until the peer explicitly reports END or CLOSED."""

    def __init__(self, pipe, index, case, role, start):
        self.pipe, self.index, self.api, self.role = pipe, index, case[role], role
        self.events = []
        self.mark = time.monotonic()
        self.start = start
        self.result = dict(role=role, api=self.api, channel=index, request=identity(body(case, role)),
                           chunks=0, visible=0, arrival_s=self.mark-start)
        self.pipe.send(f"{index} {PATHS[self.api]}")
        self.pipe.send(json.dumps(body(case, role)))
        self.more = True

    def receive(self, *, cancel=False):
        require(self.more, "no active response")
        if cancel or self.result["chunks"]:
            self.pipe.send(f"{self.index} " + ("cancel" if cancel else "next"))
        parts = self.pipe.read().split()
        require(len(parts) == 3 and parts[0] == str(self.index).encode() and parts[2].isdigit()
                and int(parts[2]) <= 4 << 20, "unexpected handler frame")
        state, size = parts[1], int(parts[2])
        require((state == b"CLOSED" and size == 0) if cancel else state in (b"NEXT", b"END"), "wrong close")
        chunk = self.pipe.read(size)
        self.more = state == b"NEXT"
        if not cancel:
            self.result["chunks"] += 1
        items = list(sse(io.BytesIO(chunk)))
        self.events.extend(items)
        self.result["events"] = len(self.events)
        if not self.more:
            self.result.update(closed=cancel, end_s=time.monotonic()-self.start)
        return items

    def until_visible(self, count):
        while self.result["visible"] < count:
            self.result["visible"] += sum(partial(v) for v in self.receive())
            require(self.more, "response ended before live check")
        self.result["boundary_s"] = time.monotonic()-self.start

    def finish(self):
        while self.more:
            self.receive()
        try:
            output = decode(self.events, self.api)
            numeric = output["text"] if re.fullmatch(r"[0-9, \t\r\n]{1,128}", output["text"]) else None
            self.result.update(answer=identity(output), numeric=numeric, tool_count=len(output["calls"]),
                               correct=not output["calls"] and numeric is not None and correct(numeric, self.role))
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            self.result.update(error=type(exc).__name__, correct=False)
        return self.result


def correct(text, role):
    return (text.strip() == "6" if role == "after" else
            bool(re.fullmatch(r"1\s*,\s*2\s*,\s*3\s*,\s*4\s*,\s*5\s*,\s*6\s*,\s*7\s*,\s*8", text.strip())))


def turn(pipe, case, start):
    if case["kind"] != "live":
        return [Reader(pipe, 0, case, case["kind"], start).finish()]
    stop = Reader(pipe, 0, case, "stop", start)
    stop.until_visible(2)
    keep = Reader(pipe, 1, case, "keep", start)
    keep.until_visible(1)
    stop.receive(cancel=True)
    # Submit immediately to the freed reader. The engine chooses its own slot.
    after = Reader(pipe, 0, case, "after", start)
    final = after.finish()
    return [stop.result, keep.finish(), final]


def lifecycle(log):
    """Extract observed task order only. Discard model paths, warnings and generated content."""
    result = []
    for line in log:
        match = re.search(rb"\bslot +(launch_slot_|release): id +(\d+) \| task (\d+) \| (processing task|stop processing):?", line)
        if match:
            state = "launch" if match[1] == b"launch_slot_" else "release"
            require((state == "launch") == (match[4] == b"processing task"), "ambiguous slot event")
            result.append([state, int(match[2]), int(match[3])])
        else:
            cancel = re.search(rb"\bsrv +stop: cancel task, id_task = (\d+)\s*$", line)
            if cancel:
                result.append(["cancel", None, int(cancel[1])])
    return result


def observe(events, live):
    """Reconstruct occupancy. Incomplete native evidence cannot give an overlap pass."""
    active, started, canceled = {}, [], set()
    observed = reused = False
    for event, slot, task in events:
        require(type(task) is int and task >= 0 and event in ("launch", "cancel", "release"), "bad event")
        if event == "cancel":
            require(slot is None and task not in canceled, "ambiguous cancel")
            canceled.add(task)
            if len(started) == 2 and len(active) == 2 and task == started[0][1]:
                observed = True
            continue
        require(type(slot) is int and 0 <= slot < WORK.concurrency, "invalid slot")
        if event == "launch":
            require(slot not in active and task not in {x[1] for x in started}, "live slot overwritten")
            if len(started) == 2:
                reused = (observed and started[0][0] == slot and active.get(started[1][0]) == started[1][1])
            active[slot] = task
            started.append((slot, task))
        else:
            require(active.pop(slot, None) == task, "released a different request")
    complete = not active and len(started) == (3 if live else 1)
    complete = complete and canceled == ({started[0][1]} if live else set())
    return dict(complete=complete, overlap=complete and observed, reused=complete and reused)


class SlotStream(native.Stream):
    """Allow slow launch and token production. Task time still runs throughout."""
    def read(self, n=None):
        need = b"\n" not in self.pending if n is None else len(self.pending)<n
        if need:
            ready, _, _ = select.select([self.proc.stdout], [], [], SPEC["first_byte_wait_s"])
            if not ready:
                raise TimeoutError("no response from slot reader")
        # Retain the original bound for finishing a frame after its first bytes.
        return super().read(n)


def exercise(home, info, probe, options, case):
    import resource
    with tempfile.NamedTemporaryFile(dir=home, mode="w", encoding="ascii") as key, tempfile.TemporaryFile(dir=home) as log:
        key.write(secrets.token_hex(32) + "\n")
        key.flush()
        cmd, env = engine.launch(home, info, WORK, "cpu", Path(key.name), 9527, **options)
        cmd[0] = str(probe)
        with Pulse() as timer:
            start = time.monotonic()
            with subprocess.Popen(cmd, cwd=home, env=env, bufsize=0, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=log) as proc:
                try:
                    pipe = SlotStream(proc)
                    require(pipe.read() == b"READY\n", "failed to start")
                    ready = time.monotonic() - start
                    answers = turn(pipe, case, start)
                    proc.stdin.close()
                    require(proc.wait(timeout=SPEC["shutdown_s"]) == 0, "unclean native shutdown")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            wall = time.monotonic() - start
        log.seek(0)
        events = lifecycle(log)
        return dict(case=case, ready_s=ready, wall_s=wall, answers=answers, events=events,
                    peak_child=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                    wake_ms=distribution(timer.delay), wake_sum_ms=math.fsum(timer.delay))


def collect(home, probe, path):
    require(platform.system() == "Darwin" and platform.machine() == "arm64", "Apple Silicon control only")
    info = native.Library(home).load(MODEL)
    model = native.Library(home).path(MODEL)
    options = dict(bin_dir=probe.parent / "reflow/bin", threads=1, batch_threads=4)
    require(info["engine"] == "llama" and file_hash(model) == info["sha256"] == native.MODEL, "wrong weight file")
    forecast = native.describe(home, MODEL, WORK, "cpu", **options)
    require(forecast["fit"] == "likely", "insufficient headroom")
    def inputs():
        return dict(probe=file_hash(probe), weights=file_hash(model), driver=file_hash(__file__),
                    support=file_hash(native.__file__), cpp=file_hash(Path(__file__).with_suffix(".cpp")))
    initial = inputs()
    with path.open("x", encoding="ascii", newline="\n") as file:
        def emit(row):
            print(json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False), file=file, flush=True)
            os.fsync(file.fileno())
        emit(dict(configuration=SPEC, inputs=initial, plan=identity(list(plan())),
                  forecast={k: forecast[k] for k in ("fit", "workload", "ram_available", "ram_needed")}))
        done = 0
        for i, case in enumerate(plan()):
            try:
                entry = exercise(home, info, probe, options, case)
                emit(entry)
                done += len(entry["answers"])
            except (OSError, RuntimeError, ValueError, EOFError, subprocess.SubprocessError) as exc:
                emit(dict(stopped=i, exception=type(exc).__name__, unscored=SPEC["requests"]-done))
                raise
        emit(dict(stable=initial == inputs()))


def nonnegative(v):
    return type(v) in (float, int) and 0 <= v < math.inf


def score(row, case, role, channel, ready, wall):
    require((row["role"], row["api"], row["request"]) == (role, case[role], identity(body(case, role)))
            and type(row["channel"]) is int and row["channel"] == channel
            and row["closed"] is (role == "stop")
            and all(type(row[k]) is int and row[k] > 0 for k in ("events", "chunks"))
            and nonnegative(row["arrival_s"]) and nonnegative(row["end_s"])
            and ready <= row["arrival_s"] < row["end_s"] <= wall, "bad stream identity or clock")
    if case["kind"] == "live" and role != "after":
        require(type(row["visible"]) is int and (2 if role == "stop" else 1) <= row["visible"] <= row["events"]
                and nonnegative(row["boundary_s"]) and row["arrival_s"] < row["boundary_s"] < row["end_s"],
                "unobserved interruption")
    if role == "stop":
        return False
    if "error" in row:
        require(row["correct"] is False and "answer" not in row, "credited incomplete stream")
        return False
    value = row["numeric"]
    require(type(row["tool_count"]) is int and row["tool_count"] >= 0 and re.fullmatch("[0-9a-f]{64}", row["answer"])
            and (value is None or re.fullmatch(r"[0-9, \t\r\n]{1,128}", value)), "unexpected response")
    if value is not None and not row["tool_count"]:
        require(row["answer"] == identity(dict(text=value, calls=[])), "unmatched generated content")
    ok = value is not None and not row["tool_count"] and correct(value, role)
    require(row["correct"] is ok, "wrong score")
    return ok


def grade(rows):
    cases = list(plan())
    require(len(rows) == len(cases)+2 and rows[-1]["stable"] is True
            and identity(rows[0]["configuration"]) == identity(SPEC) and rows[0]["plan"] == identity(cases)
            and rows[0]["inputs"]["weights"] == SPEC["weights"], "wrong or incomplete run")
    require(set(rows[0]["inputs"]) == {"probe", "weights", "driver", "support", "cpp"}
            and all(re.fullmatch("[0-9a-f]{64}", value) for value in rows[0]["inputs"].values()),
            "missing identity")
    forecast = rows[0]["forecast"]
    require(forecast["fit"] == "likely" and identity(forecast["workload"]) == identity(vars(WORK))
            and type(forecast["ram_needed"]) is type(forecast["ram_available"]) is int and forecast["ram_needed"] > 0
            and forecast["ram_available"] >= forecast["ram_needed"] + WORK.reserve, "unsupported plan")
    peak = 0
    cases_by_round = {}
    clocks = {"keep": [], "after": [], "reference": []}
    counts = dict(eligible=0, correct=0, timely=0, incomplete=0, late=0)
    for case, row in zip(cases, rows[1:-1], strict=True):
        live = case["kind"] == "live"
        require(identity(row["case"]) == identity(case), "changed order")
        trace = observe(row["events"], live)
        ready, wall, high = row["ready_s"], row["wall_s"], row["peak_child"]
        require(nonnegative(ready) and nonnegative(wall) and 0 < ready < wall
                and type(high) is int and high >= peak and high > 0, "bad process record")
        peak = high
        wake, delay = row["wake_ms"], row["wake_sum_ms"]
        eligible = (peak <= SPEC["child_bytes"] and covered(wake, wall) and wake["p99"] <= SPEC["wake_ms"]
                    and nonnegative(delay) and wake["n"]*wake["min"] <= delay <= wake["n"]*wake["max"]
                    and abs(.05*wake["n"] + delay/1000 - wall) <= .05 + wake["max"]/1000)
        answers = row["answers"]
        offered = (("stop", 0), ("keep", 1), ("after", 0)) if live else ((case["kind"], 0),)
        if live:
            a, b, c = answers
            require(a["boundary_s"] <= b["arrival_s"] < b["boundary_s"] <= a["end_s"]
                    <= c["arrival_s"] < c["end_s"] <= b["end_s"], "wrong interruption order")
        for (role, channel), result in zip(offered, answers, strict=True):
            ok = score(result, case, role, channel, ready, wall)
            if role == "stop":
                continue
            # Charge the first request in each process for startup.
            seconds = result["end_s"] - (result["arrival_s"] if live else 0)
            clocks[role if live else "reference"].append(seconds)
            counts["eligible"] += eligible
            counts["correct"] += ok
            counts["timely"] += ok and eligible and seconds <= SPEC["seconds"]
            counts["incomplete"] += "error" in result
            counts["late"] += seconds > SPEC["seconds"]
        group = cases_by_round.setdefault((case["round"], case["stop"]), {})
        group[case["kind"]] = dict(trace=trace, answers={v["role"]: v.get("answer") for v in answers})
    results = []
    for (i, api), group in cases_by_round.items():
        live = group["live"]
        item = dict(round=i, api=api, overlap=live["trace"]["overlap"], reused=live["trace"]["reused"])
        for role in ("keep", "after"):
            digest = group[role]["answers"][role]
            item[role] = bool(digest and group[role]["trace"]["complete"] and digest == live["answers"][role])
        results.append(item)
    passed = sum(all(item[k] for k in ("keep", "after", "overlap", "reused")) for item in results)
    return dict(operations=45, responses=36, interruptions=9, verified=passed, groups=results, counts=counts,
                latency_s={k: distribution(v) for k, v in clocks.items()}, peak_child=peak,
                peak_within_forecast=peak <= forecast["ram_needed"], measured_gpu=False, speedup=False,
                all_pass=passed == 9 and counts["timely"] == 36)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ledger", type=Path)
    ap.add_argument("--home", type=Path)
    ap.add_argument("--probe", type=Path)
    args = ap.parse_args()
    if args.home or args.probe:
        require(args.home and args.probe, "local model home and trusted native test executable required")
        collect(args.home.resolve(), args.probe.resolve(), args.ledger)
    print(json.dumps(grade(list(map(strict_json, args.ledger.read_bytes().splitlines()))), indent=2, sort_keys=True))
