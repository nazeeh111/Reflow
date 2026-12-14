"""Local-only client with exact wire-stream handling and calibration."""
from __future__ import annotations

import concurrent.futures
import http.client
import json
import re
import statistics
import time
from dataclasses import asdict
from contextlib import closing

from .models import store_json, token

CALIBRATION_VERSION = 2


def strict_json(raw):
    """Prevent ambiguous fields in streamed results, schemas and tool arguments."""
    def unique(pairs):
        obj = dict(pairs)
        if len(obj)!=len(pairs):
            raise ValueError("duplicate JSON field")
        return obj

    def invalid(_):
        raise ValueError("non-finite JSON constant")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def sse(source):
    pending = []
    for raw in source:
        if len(raw) > (4 << 20):
            raise ValueError("oversized event")
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if pending:
                data = "\n".join(pending)
                pending.clear()
                yield data if data == "[DONE]" else strict_json(data)
        elif line.startswith("data:"):
            pending.append(line[5:].removeprefix(" "))
    if pending:
        raise ValueError("incomplete event stream")


def post(port, secret, path, body, timeout=900, progress=False, *, observation=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {secret}"}
        if progress:
            headers["Magnitude-Include-Progress"] = "true"
        conn.request("POST", path, json.dumps(body, ensure_ascii=False).encode(), headers)
        res = conn.getresponse()
        if observation is not None:
            queue = res.getheader("X-Reflow-Queue-Ms")
            observation.update(http_status=res.status, queue_ms=None if queue is None else float(queue))
        if res.status != 200:
            raise ValueError(f"local server returned {res.status}")
        if res.headers.get_content_type() != "text/event-stream":
            raise ValueError("expected SSE stream")
        yield from sse(res)
    finally:
        conn.close()


def chat(port, secret, model, prompt, limit=128):
    terminal = done = False
    for event in post(port, secret, "/v1/chat/completions",
                      {"model": model, "messages": [{"role": "user", "content": prompt}],
                       "stream": True, "temperature": 0, "enable_thinking": False, "max_tokens": limit}):
        if event == "[DONE]":
            done = True
            break
        if "error" in event:
            raise ValueError("local inference failed")
        for choice in event.get("choices", []):
            if choice.get("finish_reason") is not None:
                if choice["finish_reason"] != "stop":
                    raise ValueError("generation stopped before the requested answer was complete")
                terminal = True
            if content := choice.get("delta", {}).get("content"):
                yield content
    if not (terminal and done):
        raise ValueError("truncated completion")


def status_at(port, key):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
        conn.request("GET", "/reflow/status", headers={"Authorization": "Bearer " + key})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("cannot verify the active local worker")
        return json.loads(response.read())


def calibration_summary(timing):
    """Show a latency only for exact arithmetic results, including earlier saved records."""
    count = timing["correct"]
    lead = f'Calibration matched {count}/{timing["attempts"]} answers.'
    if not count:
        return lead + " No correct-answer timing."
    median = timing.get("p50_accepted_ms")
    return lead if median is None else lead + f" Median {median:,.0f} ms for correct answers."


def calibrate(home, port, info, work, device, samples=3):
    """Measure the verified active worker at this concurrency."""
    key = token(home)
    status = status_at(port, key)
    if (status.get("sha256") != info["sha256"] or status.get("workload") != asdict(work)
            or status.get("device") != device or not status.get("worker_sha256")):
        raise ValueError("calibration settings do not match the running worker")

    def once(i):
        started = time.perf_counter()
        a, b = (i % 5) + 1, (i * 3) % 4 + 1
        prompt = f"Return only the integer result of {a} + {b}."
        text, first = "", None
        failure = None
        try:
            for piece in chat(port, key, info["name"], prompt, 32):
                if first is None:
                    first = (time.perf_counter() - started) * 1000
                text += piece
        except (OSError, http.client.HTTPException, ValueError) as exc:
            failure = type(exc).__name__
        reply = text.strip()
        if failure is not None:
            outcome = "incomplete"
        elif reply == str(a + b):
            outcome = "correct"
        elif re.fullmatch(r"[+-]?[0-9]+", reply):
            outcome = "other_integer"
        else:
            outcome = "unexpected_text"
        return {"correct": outcome == "correct", "outcome": outcome, "error": failure,
                "ttft_ms": first, "elapsed_ms": (time.perf_counter() - started) * 1000}

    if not 1 <= samples <= 20:
        raise ValueError("choose 1..20 rounds")
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=work.concurrency) as pool:
        rows = []
        for i in range(samples):
            rows.extend(pool.map(once, range(i * work.concurrency, (i + 1) * work.concurrency)))
    timing = {"attempts": len(rows), "correct": sum(r["correct"] for r in rows),
              "p50_accepted_ms": None, "calibration_seconds": time.perf_counter() - start}
    timing["outcomes"] = {key: sum(r["outcome"] == key for r in rows)
                          for key in ("correct", "other_integer", "unexpected_text", "incomplete")}
    correct_times = [r["elapsed_ms"] for r in rows if r["correct"]]
    if correct_times:
        timing["p50_accepted_ms"] = statistics.median(correct_times)
    after = status_at(port, key)
    fields = ("threads", "batch_threads", "tuning_seconds", "queue", "queue_order",
              "worker_sha256", "engine", "session",
              "sha256", "device", "workload")
    if any(after.get(k) != status.get(k) for k in fields):
        raise ValueError("worker changed during calibration")
    report = {"calibration_version": CALIBRATION_VERSION,
              **{k: status.get(k) for k in fields if k != "session"}, "sha256": info["sha256"], "workload": asdict(work), "device": device,
              "timing": timing, "rows": rows, "kind": "local calibration"}
    report.update(queue=status.get("queue", 8), queue_order=status.get("queue_order", "fifo"))
    store_json(home / "calibration.json", report)
    return report
