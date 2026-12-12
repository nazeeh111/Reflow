"""Small common timing primitives. No telemetry or third party dependencies."""
import hashlib
import json
import math
import platform
import random
import statistics as stats
import threading
import time
from pathlib import Path


def percentile(data, q):
    ordered = sorted(x for x in data if x is not None)
    return ordered[math.ceil(len(ordered) * q) - 1] if ordered else None


def distribution(data):
    values = [x for x in data if x is not None]
    return {"n": len(values), **{f"p{q}": percentile(values, q / 100) for q in (50, 95, 99)},
            "min": min(values, default=None), "max": max(values, default=None)}


def paired_interval(deltas, seed=313):
    if len(deltas) < 2:
        return None
    rng = random.Random(seed)
    # The unit of resampling is the paired run, never a token or a request.
    samples = [stats.mean(rng.choices(deltas, k=len(deltas))) for _ in range(4000)]
    return [percentile(samples, .025), percentile(samples, .975)]


def identity(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def file_hash(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Pulse:
    """Delay of a low-duty host thread. This is not a GUI frame-time measurement."""
    def __init__(self):
        self.delay = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._measure, daemon=True)

    def _measure(self):
        while True:
            due = time.perf_counter() + .05
            stopped = self.stop.wait(.05)
            if not stopped or time.perf_counter() > due:
                self.delay.append(max(0, (time.perf_counter() - due) * 1000))
            if stopped:
                return

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join()


def summarize(rows, wall, pulse, rss, rss_limit, delay_limit):
    if not wall > 0:
        raise ValueError("missing run duration")
    productive = [r for r in rows if not r.get("probe")]
    passed = [r for r in productive if r["correct"] and r["latency_ms"] <= r["budget_ms"]]
    delay = distribution(pulse.delay)
    valid = (rss is not None and 0 < rss <= rss_limit and delay["p99"] is not None
             and delay["p99"] <= delay_limit)
    return {
        "eligible": valid, "arrivals": len(rows), "tasks": len(productive), "peak_worker_rss_bytes": rss,
        "host_wake_delay_ms": delay, "wall_seconds": wall, "vram_bytes": None,
        "correct": sum(bool(r["correct"]) for r in productive), "on_time": len(passed),
        "credited": len(passed) if valid else 0,
        "failures": sum(not r["correct"] for r in productive),
        "late": sum(r["latency_ms"] > r["budget_ms"] for r in productive),
        "rejected": sum(r["status"] == "rejected" for r in productive),
        "tasks_per_sec": sum(r["status"] == "complete" for r in productive) / wall,
        "correct_on_time_per_sec": len(passed) / wall if valid else 0,
        "output_tokens_per_sec": sum(r["tokens"] for r in productive) / wall,
        "first_token_ms": distribution(r.get("ttft_ms") for r in productive),
        "queue_ms": distribution(r["queue_ms"] for r in productive),
        "latency_ms": distribution(r["latency_ms"] for r in productive),
        "inter_token_ms": distribution(t for r in productive for t in r.get("itl_ms", [])),
    }
