"""Live, local checks shared by the installed CLI, desktop and research harness."""
from http.client import HTTPException
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from .client import post, status_at, strict_json
from .models import Library, token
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
                    require(isinstance(event,dict) and not event.get("error") and event.get("type") not in
                            ("message_stop","message_delta","response.completed","response.failed",
                             "response.incomplete","error") and
                            not any(c.get("finish_reason") is not None for c in event.get("choices",[])),
                            "stream ended before cancellation")
                    if (any((c.get("delta") or {}).get("content") for c in event.get("choices", []))
                            or event.get("type") == "response.output_text.delta" and event.get("delta")
                            or event.get("type") == "content_block_delta"
                            and event["delta"].get("type") == "text_delta" and event["delta"].get("text")):
                        break
                else:
                    raise ValueError("no text event to cancel")
            require(before == decode(call(request), protocol), "post-cancel result changed")


def replay(port, key, model, mixed=False, timeout=180, *, expected_sha=None):
    """Run on a dedicated local service. Intentionally closed calls are separate."""
    before = status_at(port,key)
    require(before.get("model") == model and before.get("session") and before.get("worker_sha256")
            and before.get("sha256"), "cannot verify local model")
    if expected_sha is not None:
        require(before["sha256"] == expected_sha, "server weights do not match the installed file")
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
    try:
        end = status_at(port,key)
    except (OSError, HTTPException, ValueError):
        # Preserve every completed probe and every failure even when the
        # worker disappears during the check. It cannot pass without a receipt.
        end = {}
    stable = all(before.get(k)==end.get(k) for k in ("model","session","engine","worker_sha256","sha256","workload","device"))
    return dict(model=model, engine=before.get("engine"), worker=before["worker_sha256"], sha256=before["sha256"],
                device=before["device"], workload=before["workload"], stable=stable,
                mixed=mixed, passed=stable and all(r["passed"] for r in outcomes), results=outcomes)


def local_check(home, model, port=9527):
    """Verify the requested file before sending synthetic probes to the local gateway."""
    require(type(port) is int and 1<=port<=65535, "invalid local port")
    info = Library(home).load(model)
    return replay(port,token(home),model,mixed=True,expected_sha=info["sha256"])


def describe_results(report):
    if not report["stable"]:
        return "Worker changed during checks. Results are invalid."
    failures = [v for v in report["results"] if not v["passed"]]
    count = len(report["results"])
    passed = count-len(failures)
    if failures:
        first = failures[0]
        if all(v["check"]=="tools" and v["reason"]=="second lookup missing" for v in failures):
            unit = "API" if len(failures)==1 else "APIs"
            return f"{passed}/{count} passed. The model skipped the second lookup on {len(failures)} {unit}."
        return f'{passed}/{count} passed. First failure on {first["wire"]} ({first["check"]}).'
    return f"{passed}/{count} passed. All three APIs returned the same answer after cancellation."
