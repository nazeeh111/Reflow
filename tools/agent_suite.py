"""Repeat genuine read-only tasks on one disconnected local worker."""
import argparse
import json
import os
from pathlib import Path
import platform

from reflow.models import Library, private_dir
from tools.live import server, cpu_name
from tools.offline_codex import exercise, isolation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    for arg in ("codex", "home", "output"):
        parser.add_argument("--"+arg, type=Path, required=True)
    args = parser.parse_args()
    if not isolation():
        raise ValueError("requires external network isolation")
    home = private_dir(args.home.resolve())
    info = Library(home).load(args.model)
    exe = args.codex.resolve()
    expected = exe.with_name("verified.sha256").read_text().strip()
    failures = []
    with args.output.open("x") as f:
        def emit(data):
            line = json.dumps(data, sort_keys=True, ensure_ascii=True)
            print(line, file=f, flush=True)
            print(line, flush=True)

        tuning = 2 if info["engine"] == "magnitude" else None
        emit(dict(platform=platform.release(), hardware=cpu_name(), cpu_count=os.cpu_count(),
                  weights=info["sha256"], architecture=info["architecture"], engine=info["engine"],
                  backend="cpu", network="Linux loopback only", context=32768, concurrency=1,
                  model=args.model, runner_commit=os.environ.get("REFLOW_REVISION"),
                  rounds=3, tasks=["ticket", "ticket-and-sum"], guided_command=False, tuning_seconds=tuning))
        with server(home, args.model, "product", 32768, 1, tuning=tuning) as (port, _, _, startup):
            emit(dict(mode="product", startup_seconds=startup, authenticated=True))
            for index in range(3):
                for simple in (True, False):
                    try:
                        result = exercise(home, args.model, port, exe, private_dir(home / "agent"), 420,
                                          trusted_sha256=expected, ticket_only=simple)
                    except Exception as exc:
                        result = dict(task="ticket" if simple else "ticket-and-sum", correct=False,
                                      error=type(exc).__name__)
                    emit(dict(test="disconnected-codex", round=index, **result))
                    if not result["correct"]:
                        failures.append([index, result["task"]])
        emit(dict(failures=failures, network_still_isolated=isolation()))
    if failures or not isolation():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
