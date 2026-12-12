"""Probe a running local worker. Always record failed protocol tests."""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from reflow.cli import home_dir
from reflow.client import post, status_at
from reflow.models import token
from reflow.client import strict_json
from .protocols import PATHS, decode, payload, require


def check(call, protocol, model, mode):
    if mode == "schema":
        obj = decode(call(payload(protocol, model, 'Return a JSON object with integer n equal to 7.', mode)),
                     protocol)
        value = strict_json(obj["text"])
        require(value == {"n": 7} and type(value["n"]) is int and not obj["calls"], "wrong schema result")
    elif mode == "tools":
        obj = decode(call(payload(protocol, model, "Call lookup twice in order, first n=4 then n=7.", mode)),
                     protocol)
        observed = [(c["name"], c["arguments"]) for c in obj["calls"]]
        require(all(isinstance(a,dict) and type(a.get("n")) is int for _,a in observed),
                "tool argument is not an integer")
        if observed == [("lookup", {"n":4})]:
            raise ValueError("second lookup missing")
        require(observed == [("lookup", {"n": 4}), ("lookup", {"n": 7})],
                "wrong tool order or arguments")
    else:
        request = payload(protocol, model, "Answer with the single digit 6 and no other text.")
        before = decode(call(request), protocol)
        require(before["text"].strip() == "6" and not before["calls"], "incorrect first response")
        if mode == "cancel":
            with closing(call(payload(protocol, model, "Count from one to one hundred in words."))) as stream:
                for event in stream:
                    if not isinstance(event, dict):
                        continue
                    if (any((c.get("delta") or {}).get("content") for c in event.get("choices", []))
                            or event.get("type") == "response.output_text.delta"
                            or event.get("type") == "content_block_delta"
                            and event["delta"].get("type") == "text_delta"):
                        break
                else:
                    raise ValueError("no text event to cancel")
            require(before == decode(call(request), protocol), "post-cancel result changed")


def replay(port, key, model, mixed=False, timeout=180):
    """Run on a dedicated local service. Intentionally closed calls are separate."""
    before = status_at(port,key)
    require(before.get("model") == model and before.get("session") and before.get("worker_sha256")
            and before.get("sha256"), "cannot verify local model")
    require(not before["counters"]["active"] and not before["counters"]["queued"], "service busy")

    def probe(protocol, mode, arrival):
        begin = time.monotonic()
        row = dict(wire=protocol, check=mode, dispatch_ms=(begin-arrival)*1000, requests=[])
        def call(body):
            evidence = {}
            row["requests"].append(evidence)
            return post(port,key,PATHS[protocol],body,timeout=timeout,observation=evidence)
        try:
            if mode == "cancel":
                start = status_at(port,key)["counters"]["cancelled"]
            check(call,protocol,model,mode)
            if mode == "cancel":
                interruptions = status_at(port,key)["counters"]["cancelled"] - start
                row["observed_cancellations"] = interruptions
                require(interruptions == 1, "missing or ambiguous cancellation")
            row.update(passed=True, failure=None, reason=None)
        except Exception as exc:
            row.update(passed=False, failure=type(exc).__name__,
                       reason=str(exc)[:120] if isinstance(exc,ValueError) else None)
        row["elapsed_ms"] = (time.monotonic()-arrival)*1000
        return row

    outcomes = []
    modes = ("text","schema","tools")
    if mixed:
        # Latin square. Each wave has one of each task type and one of each API.
        with ThreadPoolExecutor(max_workers=3) as pool:
            for wave in range(3):
                arrival = time.monotonic()
                work = [pool.submit(probe,p,modes[(i+wave)%3],arrival) for i,p in enumerate(PATHS)]
                outcomes.extend(f.result() for f in work)
    else:
        outcomes.extend(probe(p,m,time.monotonic()) for p in PATHS for m in modes)
    # Only one client may be closing streams while we check counter changes.
    outcomes.extend(probe(p,"cancel",time.monotonic()) for p in PATHS)
    end = status_at(port,key)
    stable = all(before.get(k)==end.get(k) for k in ("model","session","worker_sha256","sha256","workload","device"))
    return dict(model=model, worker=before["worker_sha256"], sha256=before["sha256"],
                device=before["device"], workload=before["workload"], stable=stable,
                mixed=mixed, passed=stable and all(r["passed"] for r in outcomes), results=outcomes)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model")
    ap.add_argument("--port", type=int, default=9527)
    ap.add_argument("--home", type=Path, default=home_dir())
    ap.add_argument("--mixed", action="store_true", help="offer three simultaneous requests in each wave")
    args = ap.parse_args()
    report = replay(args.port, token(args.home), args.model, args.mixed)
    print(json.dumps(report, indent=2),flush=True)
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
