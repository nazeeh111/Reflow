#!/usr/bin/env bash
set -eu
test "$(id -u)" != "0"
python -c 'from tools.offline_codex import isolation; import sys; sys.exit(0 if isolation() else "unexpected network interface or route")'
test -z "$(ip -4 route list default)"
test -z "$(ip -6 route list default)"
export REFLOW_PUBLIC_TEST=1
if [ "$EXPERIMENT" = "guided" ]; then
    # Check the packaged sandbox in this same isolated account, independently
    # of model output. This diagnostic never earns agent task credit.
    mkdir -m 700 -p work/sandbox-home work/empty
    (
        export CODEX_HOME="$PWD/work/sandbox-home"
        binary="$PWD/work/codex/codex"
        cd work/empty
        timeout 20 "$binary" sandbox -c 'sandbox_mode="read-only"' -- /usr/bin/printf 'sandbox self-test succeeded\n'
    )
fi
if [ "$EXPERIMENT" = "codex-wire" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.turn_fixture
fi
if [ "$EXPERIMENT" = "surface" ]; then
    exec python -m tools.codex_surface "$MODEL"
fi
python -m unittest discover
if [ "$EXPERIMENT" = "arithmetic" ]; then
    test "$MODEL" = qwen3-06b
    exec python -m research.arithmetic evidence/live/arithmetic.jsonl --home work/profile
fi
if [ "$EXPERIMENT" = "variance" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.variance evidence/live/variance.jsonl --home work/profile
fi
if [ "$EXPERIMENT" = "hint-a" ] || [ "$EXPERIMENT" = "hint-b" ]; then
    test "$MODEL" = qwen35-08b
    exec python -m research.hint_check evidence/live/hint-check.jsonl --home work/profile --panel "${EXPERIMENT#hint-}"
fi
if [ "$EXPERIMENT" = "guidance-a" ] || [ "$EXPERIMENT" = "guidance-b" ]; then
    test "$MODEL" = qwen35-08b
    exec python -m research.hint_check evidence/live/guidance.jsonl --home work/profile --panel "${EXPERIMENT#guidance-}" --extension
fi
if [ "$EXPERIMENT" = "hint-pilot" ]; then
    test "$MODEL" = qwen35-08b
    exec python -m research.hint_pilot evidence/live/hint-pilot.jsonl --home work/profile
fi
if [ "$EXPERIMENT" = "backlog" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.backlog_live evidence/live/backlog.jsonl --home work/profile
fi
if [ "$EXPERIMENT" = "intermediate-a" ] || [ "$EXPERIMENT" = "intermediate-b" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.prefill evidence/live/intermediate.jsonl --home work/profile --intermediate "${EXPERIMENT#intermediate-}"
fi
if [ "$EXPERIMENT" = "wave" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.prefill evidence/live/wave.jsonl --home work/profile --wave
fi
if [ "$EXPERIMENT" = "prefill" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.prefill evidence/live/prefill.jsonl --home work/profile
fi
if [ "$EXPERIMENT" = "sampling" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.sampling evidence/live/sampling.jsonl --home work/profile
fi
if [ "$EXPERIMENT" = "codex-matched-a" ] || [ "$EXPERIMENT" = "codex-matched-b" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.agent_steps evidence/live/codex-matched.jsonl --home work/profile --codex work/codex/codex --panel "${EXPERIMENT#codex-matched-}" --registration work/registered.json
fi
if [ "$EXPERIMENT" = "codex-greedy-a" ] || [ "$EXPERIMENT" = "codex-greedy-b" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.agent_steps evidence/live/codex-greedy.jsonl --home work/profile --codex work/codex/codex --panel "${EXPERIMENT#codex-greedy-}" --registration work/registered.json
fi
if [ "$EXPERIMENT" = "codex-steps-a" ] || [ "$EXPERIMENT" = "codex-steps-b" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.agent_steps evidence/live/codex-steps.jsonl --home work/profile --codex work/codex/codex --panel "${EXPERIMENT#codex-steps-}"
fi
if [ "$EXPERIMENT" = "codex-project" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.project_check evidence/live/project.jsonl --home work/profile --codex work/codex/codex
fi
if [ "$EXPERIMENT" = "codex-extract" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.diagnosis_pairs evidence/live/code-tasks.jsonl --home work/profile --codex work/codex/codex
fi
if [ "$EXPERIMENT" = "codex-final-turn" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.final_turn evidence/live/code-tasks.jsonl --home work/profile --codex work/codex/codex
fi
if [ "$EXPERIMENT" = "codex-schema-pilot" ]; then
    test "$MODEL" = qwen35-4b
    exec python -m research.structured_agent evidence/live/code-tasks.jsonl --home work/profile --codex work/codex/codex
fi
if [ "$EXPERIMENT" = "codex-code" ] || [ "$EXPERIMENT" = "codex-format" ]; then
    test "$MODEL" = qwen35-4b
    flags=()
    if [ "$EXPERIMENT" = "codex-format" ]; then flags+=(--examples); fi
    exec python -m research.code_tasks "${flags[@]}" --home work/profile --codex work/codex/codex --output evidence/live/code-tasks.jsonl
fi
if [ "$EXPERIMENT" = "tool-return" ]; then
    test "$MODEL" = qwen35-08b
    exec python -m research.tool_return --home work/profile --output evidence/live/tool-return.jsonl
fi
if [ "$EXPERIMENT" = "tool-order" ]; then
    test "$MODEL" = qwen35-08b
    exec python -m research.tool_order --home work/profile --output evidence/live/tool-order.jsonl
fi
if [ "$EXPERIMENT" = "provider" ]; then
    exec python -m research.provider --home work/profile --output evidence/live/provider.jsonl
fi
if [ "$EXPERIMENT" = "primed" ]; then
    exec python -m research.slots --plan 4 --prime --home work/profile --output evidence/live/slots.jsonl
fi
if [ "$EXPERIMENT" = "four" ]; then
    exec python -m research.slots --plan 4 --home work/profile --output evidence/live/slots.jsonl
fi
if [ "$EXPERIMENT" = "slots" ]; then
    exec python -m research.slots --home work/profile --output evidence/live/slots.jsonl
fi
if [ "$EXPERIMENT" = "codex-pairs" ] || [ "$EXPERIMENT" = "codex-pilot" ] || [ "$EXPERIMENT" = "codex-check" ]; then
    flags=()
    if [ "$EXPERIMENT" = "codex-check" ]; then flags+=(--instruction); fi
    if [ "$EXPERIMENT" = "codex-pilot" ]; then flags+=(--pilot); fi
    exec python -m research.codex_pairs --home work/profile --codex work/codex/codex --output evidence/live/codex-pairs.jsonl "${flags[@]}"
fi
if [ "$EXPERIMENT" = "reuse" ] || [ "$EXPERIMENT" = "disabled" ]; then
    exec python -m tools.product "$MODEL" --home work/profile --output evidence/live/product.jsonl --confirm "$EXPERIMENT"
fi
if [ "$EXPERIMENT" = "admission" ]; then
    exec python -m tools.product "$MODEL" --home work/profile --output evidence/live/product.jsonl --deadlines
fi
if [ "$EXPERIMENT" = "product" ]; then
    exec python -m tools.product "$MODEL" --home work/profile --output evidence/live/product.jsonl
fi
if [ "$EXPERIMENT" = "agent" ]; then
    exec python -m tools.agent_suite "$MODEL" --home work/profile --codex work/codex/codex --output evidence/live/observations.jsonl
fi
if [ "$EXPERIMENT" = "no-reuse" ]; then
    exec python -m research.frozen "$MODEL" --home work/profile --output evidence/live/paired.jsonl --no-reuse
fi
if [ "$EXPERIMENT" = "frozen" ]; then
    exec python -m research.frozen "$MODEL" --home work/profile --output evidence/live/paired.jsonl
fi
if [ "$EXPERIMENT" = "startup" ]; then
    exec python -m research.startup "$MODEL" --home work/profile --output evidence/live/startup.jsonl
fi
if [ "$EXPERIMENT" = "smoke" ] || [ "$EXPERIMENT" = "guided" ]; then
    flags=()
    if [ "$EXPERIMENT" = "guided" ]; then
        flags+=(--guided)
        if [ "$MODEL" != qwen3-06b ]; then flags+=(--product-tuning 2); fi
    elif [ "$MODEL" = qwen35-08b ]; then
        flags+=(--baseline)
    fi
    python -m tools.live "$MODEL" --home work/profile --output evidence/live/observations.jsonl --codex work/codex/codex "${flags[@]}"
elif [ "$EXPERIMENT" = "trace" ]; then
    python -m tools.live "$MODEL" --home work/profile --output evidence/live/observations.jsonl --direct
else
    python -m research.paired "$MODEL" --home work/profile --output evidence/live/paired.jsonl
fi
