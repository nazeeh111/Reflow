#!/usr/bin/env bash
set -euo pipefail
test "$(id -u)" != "0"
python3 -c 'from tools.offline_codex import isolation; import sys; sys.exit(0 if isolation() else "isolation missing")'
python3 -m unittest tests.test_ownership tests.test_control tests.test_simulation
dir=work/simulation
if [[ "$1" == draw ]]; then
    test ! -f evidence/simulation/replays.jsonl
    python3 -m research.sim_study --write "$dir/replays.jsonl"
else
    test "$1" = replay
    cp evidence/simulation/replays.jsonl "$dir/replays.jsonl"
fi
python3 -m research.sim_summary "$dir/replays.jsonl" > "$dir/summary.json"
if [[ "$1" == replay ]]; then
    cmp evidence/simulation/summary.json "$dir/summary.json"
    python3 -m unittest tests.test_sensitivity
    python3 -m research.sensitivity --check
fi
python3 - <<'PY'
import json,subprocess
from pathlib import Path
from research.measure import file_hash
from tools.offline_codex import isolation
from research.sim_study import SOURCES
root=Path("work/simulation")
p=root/"replays.jsonl"
with p.open("rb") as f:
    head=json.loads(next(f))
    seeds=[row["seed"] for row in map(json.loads,f) if "seed" in row]
rev=head["frozen"]["revision"]
subprocess.run(["git","merge-base","--is-ancestor",rev,"HEAD"],check=True)
subprocess.run(["git","diff","--exit-code",rev,"HEAD","--",*SOURCES],check=True)
if not isolation():
    raise ValueError("isolation lost")
receipt=dict(revision=rev,sha256=file_hash(p),frozen=head["sha256"],seeds=seeds,
             summary=file_hash(root/"summary.json"),hardware=False)
print("SIMULATED",json.dumps(receipt,separators=(",",":")))
PY
