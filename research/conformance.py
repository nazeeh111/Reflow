"""Probe a running local worker using the same checks as the installed app."""
import argparse
import json
from pathlib import Path

from reflow.cli import home_dir
from reflow.conformance import check, replay
from reflow.models import token

__all__ = ["check", "replay", "main"]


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
