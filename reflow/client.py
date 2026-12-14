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

from .models import CATALOG, store_json, token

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
        if path == "/anthropic/v1/messages":
            headers["Anthropic-Version"] = "2023-06-01"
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
    extra = timing.get("structured")
    if extra:
        lead = (f'Calibration matched {count}/{timing["attempts"]} text answers '
                f'and {extra["correct"]}/{extra["attempts"]} JSON answers.')
        if not extra["correct"]:
            return lead + " No correct-answer timing."
        return lead + f' Median {extra["p50_accepted_ms"]:,.0f} ms for correct JSON.'
    lead = f'Calibration matched {count}/{timing["attempts"]} answers.'
    if not count:
        return lead + " No correct-answer timing."
    median = timing.get("p50_accepted_ms")
    return lead if median is None else lead + f" Median {median:,.0f} ms for correct answers."


def _structured_sum(port, key, model, a, b):
    # Measure a distinct output contract. Never strip an explanation to give
    # a plain-text answer credit, and never include the expected sum.
    from .protocols import decode, payload, require
    prompt = f"Return a JSON object with the integer sum of {a} + {b} in the field n."
    body = payload("chat", model, prompt, "schema", 32)
    started = time.perf_counter()
    first = None

    def events():
        nonlocal first
        for event in post(port, key, "/v1/chat/completions", body):
            if first is None and isinstance(event, dict) and any(
                    (c.get("delta") or {}).get("content") for c in event.get("choices", [])):
                first = (time.perf_counter() - started) * 1000
            yield event

    error = None
    try:
        result = decode(events(), "chat")
        require(not result["calls"], "tool in calibration")
        value = strict_json(result["text"])
        require(isinstance(value, dict) and set(value) == {"n"} and type(value["n"]) is int,
                "unexpected local calibration result")
        outcome = "correct" if value["n"] == a + b else "other_integer"
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        error, outcome = type(exc).__name__, "incomplete"
    return {"correct": outcome == "correct", "outcome": outcome, "error": error,
            "ttft_ms": first, "elapsed_ms": (time.perf_counter() - started) * 1000}


def _timing(rows, seconds):
    accepted = [r["elapsed_ms"] for r in rows if r["correct"]]
    return {"attempts": len(rows), "correct": len(accepted),
            "p50_accepted_ms": statistics.median(accepted) if accepted else None,
            "calibration_seconds": seconds,
            "outcomes": {k: sum(r["outcome"] == k for r in rows)
                         for k in ("correct", "other_integer", "unexpected_text", "incomplete")}}


def calibrate(home, port, info, work, device, samples=3):
    """Measure the verified active worker at this concurrency."""
    key = token(home)
    status = status_at(port, key)
    if (status.get("sha256") != info["sha256"] or status.get("workload") != asdict(work)
            or status.get("model", info["name"]) != info["name"]
            or status.get("device") != device or not status.get("worker_sha256")):
        raise ValueError("calibration settings do not match the running worker")

    def once(i, structured=False):
        started = time.perf_counter()
        a, b = (i % 5) + 1, (i * 3) % 4 + 1
        if structured:
            return _structured_sum(port, key, info["name"], a, b)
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
    def measure(pool, structured):
        start = time.perf_counter()
        rows = []
        for i in range(samples):
            indices = range(i * work.concurrency, (i + 1) * work.concurrency)
            rows.extend(pool.map(once, indices, [structured] * work.concurrency))
        return rows, _timing(rows, time.perf_counter() - start)

    start = time.perf_counter()
    extra = None
    with concurrent.futures.ThreadPoolExecutor(max_workers=work.concurrency) as pool:
        rows, timing = measure(pool, False)
        if (info["sha256"] == CATALOG["qwen3-06b"]["sha256"] and device == "cpu"
                and status["engine"] == "llama" and timing["outcomes"]["unexpected_text"] == len(rows)):
            extra, timing["structured"] = measure(pool, True)
    if extra is not None:
        timing["text_seconds"] = timing["calibration_seconds"]
        timing["total_attempts"] = len(rows) + len(extra)
    timing["calibration_seconds"] = time.perf_counter() - start
    after = status_at(port, key)
    fields = ("model", "threads", "batch_threads", "tuning_seconds", "queue", "queue_order",
              "worker_sha256", "engine", "session",
              "sha256", "device", "workload")
    if any(after.get(k) != status.get(k) for k in fields):
        raise ValueError("worker changed during calibration")
    report = {"calibration_version": CALIBRATION_VERSION,
              **{k: status.get(k) for k in fields if k not in ("model","session")}, "sha256": info["sha256"], "workload": asdict(work), "device": device,
              "timing": timing, "rows": rows, "kind": "local calibration"}
    report.update(queue=status.get("queue", 8), queue_order=status.get("queue_order", "fifo"))
    if extra is not None:
        report["structured_rows"] = extra
    store_json(home / "calibration.json", report)
    return report
