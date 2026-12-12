"""Cancel actual SSE calls at observed boundaries, compare fresh processes."""
import time
from contextlib import closing

from reflow.client import post
from tools.live import DIRECT_TUNING_SECONDS, server, get
from .measure import identity
from .protocols import decode, payload, PATHS


def request_body(model, prompt, salt):
    body = payload("chat", model, prompt, limit=96)
    body.update(seed=11, cache_salt=salt, cache_prompt=True, top_p=1.0, stream_options={"include_usage": True})
    return body


def check_completion(port, secret, body):
    events = list(post(port, secret, PATHS["chat"], body, timeout=180, progress=True))
    result = decode(events, "chat")
    usage = next((e["usage"] for e in events if isinstance(e, dict) and e.get("usage")), None)
    if not result["text"].strip() or result["calls"] or not usage or usage["completion_tokens"] < 2:
        raise ValueError("missing multi-token integrity control")
    return {"sha256": identity(result), "completion_tokens": usage["completion_tokens"],
            "prompt_tokens": usage["prompt_tokens"]}


def interrupt(port, secret, body, boundary):
    chunks = 0
    with closing(post(port, secret, PATHS["chat"], body, timeout=180, progress=True)) as stream:
        for event in stream:
            if not isinstance(event, dict):
                continue
            progress = event.get("progress", {})
            if boundary == "prefill" and progress.get("phase") == "prefill":
                if 0 < progress["completed_tokens"] < progress["total_tokens"]:
                    return {"prefill": progress["completed_tokens"], "prompt": progress["total_tokens"]}
            chunks += sum(bool((c.get("delta") or {}).get("content")) for c in event.get("choices", []))
            if boundary == "decode" and chunks >= 2:
                return {"visible_chunks": chunks}
    raise ValueError("worker did not report the requested interruption boundary")


def check_direct(home, name, arm, context, repeats=3, cache_factory=None):
    """Measure output integrity, not absolute time until physical deallocation."""
    def worker():
        return server(home, name, arm.mode, context, arm.slots, arm.prefill, arm.threads,
                      tuning=DIRECT_TUNING_SECONDS, exact_cache=cache_factory() if cache_factory else None)
    rows = []
    for i in range(repeats):
        salt = f"reflow-direct-{i}"
        base = "Local test. " * 65
        probe = request_body(name, base + "Write only the numbers from 1 through 5 separated by commas.", salt)
        try:
            with worker() as state:
                expected = check_completion(*state[:2], probe)
            with worker() as state:
                for boundary, suffix in (("prefill", "Check every number. " * 450 + "What is 12 plus 13?"),
                                         ("decode", "Count from one to a hundred in words.")):
                    started = time.perf_counter()
                    position = interrupt(*state[:2], request_body(name, base + suffix, salt), boundary)
                    elapsed = time.perf_counter() - started
                    actual = check_completion(*state[:2], probe)
                    rows.append(dict(repeat=i, boundary=boundary, observed=position, seconds=elapsed,
                                     expected=expected, actual=actual, passed=expected == actual))
        except Exception as exc:
            rows.append(dict(repeat=i, passed=False, error=type(exc).__name__, reason=str(exc)[:200]))
    return dict(direct_integrity=arm.name, passed=len(rows) == repeats*2 and all(r["passed"] for r in rows),
                repeat_count=repeats, results=rows)
