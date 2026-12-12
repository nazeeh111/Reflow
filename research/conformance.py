"""Probe a running local worker. Always record failed protocol tests."""
import argparse
import json
from contextlib import closing
from pathlib import Path

from reflow.cli import home_dir
from reflow.client import post
from reflow.models import token
from .protocols import PATHS, decode, payload, require


def check(call, protocol, model, mode):
    if mode == "schema":
        obj = decode(call(payload(protocol, model, 'Return a JSON object with integer n equal to 7.', mode)),
                     protocol)
        value = json.loads(obj["text"])
        require(value == {"n": 7} and type(value["n"]) is int and not obj["calls"], "wrong schema result")
    elif mode == "tools":
        obj = decode(call(payload(protocol, model, "Call lookup twice in order, first n=4 then n=7.", mode)),
                     protocol)
        require([(c["name"], c["arguments"]) for c in obj["calls"]] ==
                [("lookup", {"n": 4}), ("lookup", {"n": 7})], "wrong tool order or arguments")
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


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model")
    ap.add_argument("--port", type=int, default=9527)
    ap.add_argument("--home", type=Path, default=home_dir())
    args = ap.parse_args()
    key = token(args.home)
    failures = 0
    for wire, path in PATHS.items():
        for mode in ("text", "cancel", "schema", "tools"):
            problem = None
            try:
                check(lambda body: post(args.port, key, path, body), wire, args.model, mode)
            except Exception as exc:
                problem = type(exc).__name__ + (": " + str(exc) if isinstance(exc, ValueError) else "")
                failures += 1
            print(json.dumps({"wire": wire, "check": mode, "pass": not problem, "failure": problem}), flush=True)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
