"""Reproducible CPU controls, with a separate post-cancellation integrity check.

Run at repository root with python -m research.replay_cpu --help.
The probe runs the fallback library directly. There is no HTTP or agent score here.
"""
import argparse
import json
import os
import platform
import random
import subprocess
import queue
import threading
import secrets
import statistics
import time
from pathlib import Path

from .measure import Pulse, file_hash, identity, summarize, distribution

clock = time.perf_counter
THREADS = {"four": (4, 4), "one": (1, 1), "split": (1, 4)}
POLICIES = {"serial": (1, False, 512), "batched": (2, False, 512),
            "prefix": (2, True, 512), "chunked": (2, True, 4)}
MODEL = "7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa"
RUNTIME = "aa16847d7c49c1094d076dc8e1cdd2413b485a98"


def workload(seed):
    r = random.Random(seed)
    x, y = r.sample(range(1, 5), 2)
    label = r.randrange(3, 8)
    # Exact next-token controls, including a two-token JSON suffix and
    # related requests whose final prompt tokens differ. No task is a retry.
    return [
        dict(name="sum", at=0, prompt=f"{x} + {y} = ", expected=str(x + y), cap=1, budget=60000),
        dict(name="json", at=0, prompt='{"a":%d,"b":%d,"c":' % (label-2, label-1),
             expected=str(label) + "}", cap=2, budget=90000),
        dict(name="related", at=120, prompt=f"{x} + {y+1} = ", expected=str(x + y + 1),
             cap=1, budget=120000),
        dict(name="sequence", at=240, prompt=f"{label-2}, {label-1}, {label}, ",
             expected=str(label+1), cap=1, budget=150000),
        dict(name="code", at=480, prompt=f">>> len('{'x' * label}')\n", expected=str(label),
             cap=1, budget=180000),
    ]


class Probe:
    def __init__(self, args, threads):
        self.child = subprocess.Popen(
            [str(args.probe.resolve()), str(args.model.resolve()), *map(str, THREADS[threads]),
             "2", args.backends], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            env={k: v for k, v in os.environ.items() if k in {"PATH", "SYSTEMROOT", "TMPDIR", "HOME"}})
        self.peak = None
        self.previous = [None, None]
        self.lines = queue.Queue()
        self.timeout = args.timeout
        self.reader = threading.Thread(target=self._read_pipe, daemon=True)
        self.reader.start()
        try:
            state = self.read()
            if state.get("ready") is not True:
                raise RuntimeError("probe not ready")
            self.images = [Path(bytes.fromhex(x).decode()) for x in state["loaded_hex"]]
            if hasattr(args, "images") and self.images != args.images:
                raise RuntimeError("loaded library identity changed")
        except BaseException:
            self.close()
            raise

    def _read_pipe(self):
        try:
            for line in self.child.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def read(self):
        try:
            raw = self.lines.get(timeout=self.timeout)
        except queue.Empty as e:
            self.child.kill()
            raise TimeoutError("worker response timed out") from e
        if not raw:
            raise RuntimeError(f"engine stopped, code {self.child.poll()}")
        value = json.loads(raw)
        if value.get("rss_bytes"):
            self.peak = max(self.peak or 0, value["rss_bytes"])
        return value

    def command(self, line):
        self.child.stdin.write(line + "\n")
        self.child.stdin.flush()
        return self.read()

    def begin(self, slot, prompt, cache):
        return self.command(f"begin {slot} {int(cache)} {prompt.encode().hex()}")

    def close(self):
        if self.child.poll() is None:
            try:
                self.child.stdin.write("quit\n")
                self.child.stdin.flush()
                self.child.wait(timeout=15)
            except (subprocess.TimeoutExpired, BrokenPipeError):
                self.child.kill()
                self.child.wait()
        self.reader.join(timeout=5)
        self.child.stdout.close()
        self.child.stdin.close()


def run(probe, tasks, policy, start, rows, queues, launches):
    width, cache, quantum = POLICIES[policy]
    active, pending = {}, list(tasks)
    while active or pending:
        for slot in range(width):
            if slot in active or not pending:
                continue
            t = pending[0]
            if clock() - start < t["at"] / 1000:
                break
            pending.pop(0)
            arrival = start + t["at"] / 1000
            queue = (clock() - arrival) * 1000
            queues[t["name"]] = queue
            row = dict(name=t["name"], queue_ms=queue, tokens=0, budget_ms=t["budget"],
                       slot=slot, previous=probe.previous[slot],
                       output="", correct=False, itl_ms=[], ids=[], logits=[])
            if queue >= t["budget"]:
                rows.append(dict(row, latency_ms=queue, status="rejected"))
                continue
            row.update(probe.begin(slot, t["prompt"], cache))
            active[slot] = (t, arrival, row)
        if not active:
            if pending:
                time.sleep(max(0, pending[0]["at"] / 1000 - (clock() - start)))
            continue
        result = probe.command(f"step {quantum}")
        now = clock()
        launches.append({"batch": len(active), "tokens": result["tokens"], "ms": result["process_ms"]})
        for sample in result["results"]:
            slot = sample["slot"]
            t, arrival, row = active[slot]
            elapsed = (now - arrival) * 1000
            if row["tokens"]:
                row["itl_ms"].append(elapsed - row["last"])
            else:
                row["ttft_ms"] = elapsed
            row["last"] = elapsed
            row["tokens"] += 1
            row["ids"].append(sample["token"])
            row["logits"].append(sample["fingerprint"])
            row["output"] += bytes.fromhex(sample["bytes"]).decode("utf-8", "replace")
            if row["tokens"] == t["cap"] or sample["eog"]:
                del row["last"]
                row.update(latency_ms=elapsed, status="complete", correct=row["output"] == t["expected"])
                rows.append(row)
                probe.command(f"finish {slot}")
                probe.previous[slot] = t["name"]
                del active[slot]
    return sorted(rows, key=lambda row: row["name"])



def integrity(args, threads):
    """Cancel one decode after it consumed a generated token, then a partial prefill."""
    x, y, z = ("1 + 2 = ", "2 + 2 = ", "1 + 3 = ")

    def step(worker):
        return {sample["slot"]: sample for sample in worker.command("step 512")["results"]}

    def output(worker, slot, text, cache, count):
        hit = worker.begin(slot, text, cache)["hit"]
        result = [step(worker)[slot] for _ in range(count)]
        worker.command(f"finish {slot}")
        return hit, result

    def reference(slot, text, count):
        fresh = Probe(args, threads)
        try:
            return output(fresh, slot, text, False, count)[1]
        finally:
            fresh.close()

    probe = Probe(args, threads)
    try:
        prompt = probe.begin(0, x, False)["prompt"]
        probe.begin(1, y, False)
        initial, decoded = step(probe), step(probe)
        cancelled = probe.command("cancel 0")
        continued = step(probe)[1]
        probe.command("finish 1")
        decode_hit, replay = output(probe, 0, x, True, 2)
        hit, reused = output(probe, 0, z, True, 2)
        probe.begin(0, z, False)
        if probe.command("step 2")["results"]:
            raise RuntimeError("partial prefill emitted output")
        partial = probe.command("cancel 0")
        prefill_hit, after_prefill = output(probe, 0, z, True, 2)
    finally:
        probe.close()
    ref_x, ref_y, ref_z = reference(0, x, 2), reference(1, y, 3), reference(0, z, 2)
    checks = {"interrupted": [[initial[0], decoded[0]], ref_x], "replay": [replay, ref_x],
              "survivor": [[initial[1], decoded[1], continued], ref_y],
              "reused": [reused, ref_z], "prefill": [after_prefill, ref_z]}
    tokens_ok = all([t["token"] for t in a] == [t["token"] for t in b] for a, b in checks.values())
    bits_ok = all(a == b for a, b in checks.values())
    ok = (hit >= 3 and decode_hit == prefill_hit == 0 and cancelled["kv_before"] > prompt and
          cancelled["retained"] == partial["retained"] == 0 and partial["kv_before"] == 2 and bits_ok)
    return {"integrity": ok, "greedy_equal": tokens_ok, "fingerprint_equal": bits_ok,
            "prompt": prompt, "cancel": cancelled, "partial": partial, "prefix_tokens": hit,
            "checks": checks, "post_cancel_hits": [decode_hit, prefill_hit]}


def preserve(rows, queues, tasks, elapsed, reason):
    """Don't lose completed work or the denominator when a worker dies."""
    seen = {r["name"] for r in rows}
    for t in tasks:
        if t["name"] not in seen:
            latency = max(0, elapsed - t["at"])
            rows.append(dict(name=t["name"], status=reason, correct=False,
                             queue_ms=queues.get(t["name"], latency), tokens=0,
                             output="", budget_ms=t["budget"], latency_ms=latency))
    return sorted(rows, key=lambda row: row["name"])


def images(paths):
    return {p.name: file_hash(p) for p in paths}


def trial(args, threads, policy, tasks, record, i, limits):
    probe, dead = None, False
    try:
        for phase in ("cold", "warm"):
            rows, queues, launches, failure = [], {}, [], None
            with Pulse() as pulse:
                start = clock()
                ready = start
                try:
                    if dead:
                        raise RuntimeError("cold trial failed")
                    if probe is None:
                        probe = Probe(args, threads)
                    ready = clock()
                    rows = run(probe, tasks, policy, start, rows, queues, launches)
                    if len(rows) != len(tasks):
                        raise RuntimeError("missing work")
                except (OSError, RuntimeError, ValueError, EOFError, KeyError, IndexError) as exc:
                    failure = type(exc).__name__
                    dead = True
                    rows = preserve(rows, queues, tasks, (clock() - start) * 1000, failure)
                seconds = clock() - start
            result = summarize(rows, seconds, pulse, probe.peak if probe else None, **limits)
            if failure:
                result.update(eligible=False, credited=0, correct_on_time_per_sec=0)
            related = next(r for r in rows if r["name"] == "related")
            reuse = related.get("previous") == "sum" and related.get("hit", 0) >= 3
            record(dict(round=i, threads=threads, policy=policy, phase=phase, failure=failure,
                        load_ms=(ready - start) * 1000, rows=rows, summary=result,
                        launches=launches, intended_reuse=reuse, workload_id=identity(tasks),
                        host_load=os.getloadavg() if hasattr(os, "getloadavg") else None))
            print(i, threads, policy, phase, result["correct"], round(seconds, 2), flush=True)
    finally:
        if probe:
            probe.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--probe", type=Path, required=True)
    ap.add_argument("--backends", default="-", help="trusted llama.cpp backends")
    ap.add_argument("--threads", nargs="+", choices=THREADS, default=["split"])
    ap.add_argument("--policies", nargs="+", choices=POLICIES, default=["batched", "prefix"])
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--seed", type=int, help="omit to draw held-out values after freeze")
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--integrity-only", action="store_true")
    ap.add_argument("--integrity-runs", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=300, help="maximum seconds per worker command")
    ap.add_argument("--hardware", required=True, help="CPU identification and execution mode")
    args = ap.parse_args()
    if not 1 <= args.rounds <= 100 or not 1 <= args.integrity_runs <= 10 or not 0 < args.timeout <= 900:
        ap.error("invalid trial count or timeout")
    if len(set(args.threads)) != len(args.threads) or len(set(args.policies)) != len(args.policies):
        ap.error("duplicate arms")
    if file_hash(args.model) != MODEL:
        ap.error("model mismatch, expected the registered Qwen3 0.6B Q4_K_M control")
    batches = [(t, p) for t in args.threads for p in args.policies]
    limits = dict(rss_limit=2 << 30, delay_limit=150)
    # Resolve the actually loaded images before drawing values. Do not count
    # this as a cold model trial. Preserve OS page cache between all variants.
    prep = clock()
    discovery = Probe(args, args.threads[0])
    args.images = discovery.images
    discovery.close()
    metadata = dict(version=2, weights=MODEL, runtime_source=RUNTIME, images=images(args.images),
                    binary=file_hash(args.probe), host=args.hardware, os=platform.system(),
                    release=platform.release(), cores=os.cpu_count(), budgets=limits, context=512,
                    worker_slots=2, quantization="Q4_K_M", decoding="greedy", filesystem_cache="uncontrolled",
                    threads={k: THREADS[k] for k in args.threads}, timeout=args.timeout,
                    policies={k: POLICIES[k] for k in args.policies}, rounds=args.rounds,
                    order=[batches[::(-1 if i % 2 else 1)] for i in range(args.rounds)],
                    seed_mode="drawn" if args.seed is None else "specified",
                    integrity_only=args.integrity_only, integrity_runs=args.integrity_runs,
                    rss_scope="worker process lifetime, including cold phase",
                    probe_source=file_hash(Path(__file__).with_name("cpu_probe.cpp")),
                    harness=file_hash(Path(__file__)), metrics=file_hash(Path(__file__).with_name("measure.py")))
    with args.output.open("x") as out:
        def record(obj):
            print(json.dumps(obj, separators=(",", ":"), allow_nan=False), file=out, flush=True)
        record({"configuration": metadata, "id": identity(metadata)})
        os.fsync(out.fileno())
        for rep in range(args.integrity_runs):
            for threads in args.threads:
                try:
                    checks = integrity(args, threads)
                except Exception as exc:
                    record(dict(integrity=False, failure=type(exc).__name__, threads=threads, repeat=rep))
                    raise
                record(dict(checks, threads=threads, repeat=rep))
                if not checks["integrity"]:
                    raise SystemExit("integrity mismatch, stopped before timed trials")
        if not args.integrity_only:
            record({"preparation_seconds": clock() - prep})
            seed = args.seed if args.seed is not None else secrets.randbits(63)
            for i, order in enumerate(metadata["order"]):
                tasks = workload(seed + i)
                record({"seed": seed + i, "round": i, "workload": tasks, "id": identity(tasks)})
                for threads, policy in order:
                    trial(args, threads, policy, tasks, record, i, limits)
        stable = (images(args.images) == metadata["images"] and file_hash(args.probe) == metadata["binary"]
                  and file_hash(args.model) == MODEL)
        record({"finished": True, "identities_stable": stable})
        if not stable:
            raise SystemExit("artifacts changed during replay")


if __name__ == "__main__":
    main()
