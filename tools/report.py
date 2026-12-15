"""Report the public test corpus and measurements in the CI job log.

Only accepts our synthetic CI ledgers. Never print native logs, the model
library, prompts from a personal profile, keys, or a Codex transcript.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

HEADERS = {
    "guidance.jsonl": {"configuration","seed","offer","window","integrity","verified_end"},
    "hint-check.jsonl": {"configuration","seed","offer","window","integrity","verified_end"},
    "hint-pilot.jsonl": {"configuration","ready_s","integrity","offer","window_s","verified_end"},
    "backlog.jsonl": {"configuration","calibrated","integrity","draw","trial","verified_end"},
    "host-calls.jsonl": {"configuration","seed","start","offer","round_end","end","interruptions","panel_s",
                         "probe","probe_interruptions","guard","verified_end"},
    "wave.jsonl": {"configuration","preparation","integrity","draw","trial","verified_end","unstarted"},
    "intermediate.jsonl": {"configuration","preparation","integrity","draw","trial","verified_end","unstarted"},
    "prefill.jsonl": {"configuration","preparation","integrity","draw","trial","verified_end","unstarted"},
    "linux-startup.jsonl": {"configuration","launch","offer","integrity","stopped","verified_end"},
    "arithmetic.jsonl": {"configuration","ready_s","calibration","draw","task","verified_end"},
    "variance.jsonl": {"configuration","calibrated","trial","verified_end"},
    "project.jsonl": {"configuration","ready_s","draw","attempt","verified_end"},
    "sampling.jsonl": {"configuration","calibrated","integrity","draw","trial","verified_end"},
    "platform-calls.jsonl": {"configuration","seed","start","offer","round_end","end"},
    "tool-return.jsonl": {"configuration","draw","worker","verified_end"},
    "code-tasks.jsonl": {"configuration","calibrated","code_draw","run","verified_end"},
    "selection.jsonl": {"configuration", "draw", "worker", "verified_end"},
    "tool-order.jsonl": {"configuration", "draw", "worker", "verified_end"},
    "provider.jsonl": {"configuration", "calibrated", "seed", "arm", "verified_end"},
    "slots.jsonl": {"configuration", "calibrated", "slot_draw", "trial", "verified_end"},
    "codex-matched.jsonl": {"configuration","preparation","draw","launch","task","drained","verified_end","stopped"},
    "codex-greedy.jsonl": {"configuration","preparation","draw","launch","task","drained","verified_end","stopped"},
    "codex-steps.jsonl": {"configuration","preparation","draw","launch","task","drained","verified_end","stopped"},
    "codex-pairs.jsonl": {"configuration", "calibrated", "file_draw", "run", "verified_end"},
    "product.jsonl": {"configuration", "calibration", "queue_seed", "queue", "verified_end"},
    "startup.jsonl": {"configuration", "startup_seed", "stage", "verified_end"},
    "observations.jsonl": {"backend", "mode", "test", "failures", "counters"},
    "paired.jsonl": {"configuration", "tune_seed", "stage", "direct_integrity", "finalists",
                     "held_out", "verified_end", "error"},
}
SENSITIVE = re.compile(
    r'(?i)("(?:authorization|token|api_key|secret|session|password|bearer|env|server_key|key)"\s*:'
    r'|bearer [a-z0-9]|[a-z0-9]*://|/Users/|/home/|[A-Za-z]:\\\\|::|##\[)'
)


def render(folder, stream):
    for name, fields in HEADERS.items():
        path = folder / name
        if not path.exists():
            continue
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 5 << 20:
            raise ValueError("refusing unexpected CI data")
        raw = path.read_bytes()
        lines = raw.decode("ascii").splitlines()
        if raw != "".join(line + "\n" for line in lines).encode():
            raise ValueError("incomplete ledger")
        for line in lines:
            value = json.loads(line)
            if (not isinstance(value, dict) or not fields.intersection(value)
                    or SENSITIVE.search(line) or not line.isprintable()):
                raise ValueError("unexpected fields in public test data")
        # Short numbered lines survive runner log wrapping. The complete
        # artifact digest allows reviewers to detect missing or altered data.
        print("LEDGER", name, len(raw), hashlib.sha256(raw).hexdigest(), file=stream)
        for index, line in enumerate(lines):
            for offset in range(0, len(line), 3000):
                print("RESULT", index, offset, line[offset:offset+3000], file=stream)
        print("END_LEDGER", name, len(lines), file=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    render(parser.parse_args().folder, sys.stdout)
