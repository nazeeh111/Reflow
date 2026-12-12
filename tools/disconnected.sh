#!/usr/bin/env bash
set -eu
test "$(id -u)" != "0"
python -c 'from tools.offline_codex import isolation; import sys; sys.exit(0 if isolation() else "unexpected network interface or route")'
test -z "$(ip -4 route list default)"
test -z "$(ip -6 route list default)"
export REFLOW_PUBLIC_TEST=1
if [ "$EXPERIMENT" = "surface" ]; then
    exec python -m tools.codex_surface "$MODEL"
fi
python -m unittest discover
if [ "$EXPERIMENT" = "smoke" ]; then
    flags=()
    if [ "$MODEL" = qwen35-08b ]; then flags+=(--baseline); fi
    python -m tools.live "$MODEL" --home work/profile --output evidence/live/observations.jsonl --codex work/codex/codex "${flags[@]}"
elif [ "$EXPERIMENT" = "trace" ]; then
    python -m tools.live "$MODEL" --home work/profile --output evidence/live/observations.jsonl --direct
else
    python -m research.paired "$MODEL" --home work/profile --output evidence/live/paired.jsonl
fi
