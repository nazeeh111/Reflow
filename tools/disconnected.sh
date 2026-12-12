#!/usr/bin/env bash
set -eu
test "$(id -u)" != "0"
test "$(ls /sys/class/net)" = lo
test -z "$(ip route list default)"
python -m unittest discover
if [ "$EXPERIMENT" = "smoke" ]; then
    flags=()
    if [ "$MODEL" = qwen35-08b ]; then flags+=(--baseline); fi
    python -m tools.live "$MODEL" --home work/profile --output evidence/live/observations.jsonl --codex work/codex/codex "${flags[@]}"
else
    python -m research.paired "$MODEL" --home work/profile --output evidence/live/paired.jsonl
fi
