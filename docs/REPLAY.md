# Reproduce a check

Use a full clone for historical source checks. The Python 3.11+ standard library is sufficient for the offline regrading commands. Tk is needed for the desktop tests.

```sh
git clone https://github.com/nazeeh111/Reflow.git
cd Reflow
git rev-parse HEAD
python3 -m unittest discover -v
python3 -m research.receipts --history
python3 -m research.audit evidence/serving/paired.jsonl --git --summary evidence/serving/summary.json
python3 -m research.audit evidence/serving/frozen.jsonl --git --summary evidence/serving/frozen-summary.json
python3 -m research.audit evidence/serving/no-reuse.jsonl --git --summary evidence/serving/no-reuse-summary.json
python3 -m research.analyze evidence/mac/replay.jsonl
python3 -m research.analyze evidence/mac/heldout/mixed.jsonl
python3 -m unittest tests.test_heldout_mix
python3 -m research.cpu_replication evidence/mac/replication
python3 -m research.cpu_replication evidence/mac/native/replication
python3 -m research.portable_pairs evidence/mac/native/pairs.jsonl --mixed evidence/mac/native/suite-plain.jsonl
python3 -m research.route_cache evidence/mac/native/route-cache.jsonl
python3 -m research.live_slots evidence/mac/native/live-slots.jsonl
python3 -m research.slot_math evidence/mac/native/slot-math.jsonl
python3 -m unittest tests.test_live_slots tests.test_route_cache tests.test_slot_math
python3 -m research.agent_steps evidence/agent/codex-steps-a.jsonl
python3 -m research.agent_steps evidence/agent/codex-steps-b.jsonl
python3 -m research.agent_steps evidence/agent/codex-greedy-a.jsonl
python3 -m research.agent_steps evidence/agent/codex-greedy-b.jsonl
python3 -m research.planner_parts
python3 -m research.agent_steps evidence/agent/codex-matched-a.jsonl
python3 -m research.agent_steps evidence/agent/codex-matched-b.jsonl
python3 -m unittest tests.test_planner_study tests.test_agent_steps tests.test_greedy tests.test_matched_turn
python3 -m unittest tests.test_linux_records tests.test_apple_controls tests.test_cpu_contract
python3 -m research.hint_check --manifest evidence/qualification/guidance.json evidence/serving/guidance-a.jsonl evidence/serving/guidance-b.jsonl
python3 -m research.prefill evidence/serving/intermediate-a.jsonl evidence/serving/intermediate-b.jsonl
python3 -m research.prefill_families
python3 -m unittest tests.test_qualification_records tests.test_repeat_hint
python3 -m research.backlog_live evidence/serving/backlog-a.jsonl evidence/serving/backlog-b.jsonl
python3 -m research.hint_check --manifest evidence/qualification/hint-check.json evidence/serving/hint-check-a.jsonl evidence/serving/hint-check-b.jsonl
python3 -m research.prefill evidence/serving/wave-a.jsonl evidence/serving/wave-b.jsonl
python3 -m unittest tests.test_platform_calls tests.test_foreground tests.test_package_calls
python3 -m unittest tests.test_provider tests.test_install_evidence tests.test_slots tests.test_ledger
```

These commands check existing data. Regrading does not generate a new inference measurement. Test failures or absent results should remain visible. The original cold timeouts are intentionally retained in `evidence/serving/startup-initial.jsonl`.

## Live mixed workload and cancellation

[Install the CPU package](INSTALL.md) on the host being tested. For a source build, substitute `python3 -m reflow` for `reflow` after [building the workers](../runtime/README.md). Use a separate private home for these checks. Keep it out of Git. These POSIX shell examples use the ignored work directory. On Windows use an absolute path under a private user directory and the installed `reflow.cmd` launcher.

Prepare the weights while online, after reviewing the [publisher's model card and license](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF). The CPU fallback uses this Q8_0 file. Alternatively import the same licensed file and trusted SHA-256 under the catalog name.

```sh
mkdir -p work
reflow --home "$PWD/work/profile" plan qwen3-06b --context 4096 --concurrency 1
reflow --home "$PWD/work/profile" fetch qwen3-06b --accept-license Apache-2.0
```

Disconnect external networking, leaving loopback available. Start the server in one terminal. Use no other clients during this test.

```sh
reflow --home "$PWD/work/profile" serve qwen3-06b
```

For an installed-only check, use `reflow --home "$PWD/work/profile" check qwen3-06b` in a second terminal on the same host. The desktop's **Check APIs** button uses the same mixed check. The source command below also supports a sequential run by omitting `--mixed`. Run it from the checkout root.

```sh
python3 -m research.conformance qwen3-06b --home "$PWD/work/profile" --mixed
git status --porcelain
```

The replay sends three waves of three requests. Each wave covers all three APIs with one text, one constrained object and one ordered tool request. The roles rotate across the APIs. The cancellation checks then run one at a time. Each requires an exact initial answer, a disconnect after visible text, exactly one observed cancellation, and equality of the next answer with the initial one. Keep the complete JSON, including failures, queue times when the response header was received and elapsed time from each wave's scheduled start. A worker change or missed control fails the command. The protocol replay does not score comparative performance.

To exercise the primary Magnitude worker, repeat preparation and serving for a Qwen3.5 catalog entry. The [0.8B instruction change](tool-instruction.md) is limited to the pinned CPU file with 4,096 context tokens, one slot and a prefill of 256 tokens. Check the same file separately with `--portable` on both `plan` and `serve`. A model error is reported as a failure. Do not substitute an easier model to turn the result green.

## Linux paired comparisons

The [disconnected job](../.github/workflows/live.yml) is the executable recipe for real CPU trials. Its online step verifies pinned models and binaries. It then enters a new network namespace, brings up loopback only, drops privileges, clears the environment and runs [the selected test](../tools/disconnected.sh). Keep the upstream control inside this isolated namespace. It lacks authentication. Do not use a personal Codex account or working directory. The Codex exercises use the official pinned Linux client, file-backed random tasks and a functional read-only sandbox. Each public record omits transcripts, credentials, model files and shell output.

| Job selection | Catalog name | Question |
| --- | --- | --- |
| `tool-order` | `qwen35-08b` | Did both workers preserve call counts and argument order in the [same-weight CPU comparison](tool-choice.md)? |
| `trace`, `paired` | `qwen35-08b` | Which request stages and selected settings matter? |
| `frozen`, `no-reuse` | `qwen35-08b` | What changes with identical initial kernel files, then zero reported prompt reuse? |
| `startup` | `qwen35-08b` | How much of first launch is optional kernel search? |
| `product`, `admission`, `reuse`, `disabled` | `qwen35-4b` | How much work is lost to queuing, rejection or deadlines? |
| `slots`, `four`, `primed` | `qwen35-4b` | What changes when a fixed worker admits fewer simultaneous requests? |
| `smoke`, `agent` | `qwen35-4b` | Does the real local CLI complete the requested file tasks? |
| `codex-pairs`, `codex-check` | `qwen35-4b` | Do worker choice and calculation instructions separately affect task success? |
| `codex-code` | `qwen35-4b` | Can the disconnected client [diagnose a boundary bug](../research/CODE.md) by reading code and running its reproducer? |
| `codex-schema-pilot`, `codex-final-turn` | `qwen35-4b` | Can [Codex and structured answers](code-tasks.md#one-separate-formatting-request) work together on a known fixture? |
| `codex-extract` | `qwen35-4b` | Does a [separate formatting request](../research/CODE.md#compare-direct-and-separately-formatted-answers-on-unseen-modules) improve exact on-time diagnosis under the same deadline? |
| `codex-project` | `qwen35-4b` | Can the agent [run the actual planner](../research/CODE.md#a-read-only-task-on-reflows-actual-source) and return three exact byte counts? |
| `codex-steps-a`, `codex-steps-b` | `qwen35-4b` | [Paired planner deadlines](planner-steps.md) at 256 and 512. Use the offline commands above to check the original two jobs. Live comparisons require a fresh source revision for the two original dispatches. |
| `codex-greedy-a`, `codex-greedy-b` | `qwen35-4b` | [Controlled planner and timing](planner-greedy.md). Use the [frozen protocol](../research/GREEDY.md) for provenance. The original recovery package is time-limited. Offline regrading needs only the checkout. |
| `provider` | `qwen35-4b` | Does removing only the stock exporter affect a fixed Responses request? |
| `sampling` | `qwen35-4b` | Compare [default and unsampled stock against Reflow](../research/SAMPLING.md) across six new cold and warm rounds with and without reuse. |
| `wave` | `qwen35-4b` | Historical [startup failures](prefill.md#what-stopped-the-larger-launch). Use the offline command above. Both jobs stopped before draws. The current planner rejects this unsupported CPU setting before download. |
| `hint-a`, `hint-b` | `qwen35-08b` | [Original Linux instruction trial](hint-check.md). Use the pinned source for the unguided worker. |
| `backlog` | `qwen35-4b` | Compare [one bypass of expired targets](../research/BACKLOG.md) with FIFO and deadline order on the same worker. |
| `prefill` | `qwen35-4b` | With reuse off, do [128 or 512 tokens per step](../research/PREFILL.md) outperform 256 on both workers? |
| `arithmetic` | `qwen3-06b` | [Trace the desktop calibration](qualification.md#why-did-the-06b-calibration-show-no-time) on a locally imported file. Use revision `6896ecf0` for the study preceding the supplemental JSON check. |
| `variance` | `qwen35-4b` | Recheck [the recorded 68 + 3 error](../research/variance.py) alone and under the original burst. |

Use the [pinned study revision](https://github.com/nazeeh111/Reflow/tree/02f4ce003dd1774cf0e81f44c59cfbdfaf5fdcb4) if you need the original application behavior for the worker comparison. The [paired instruction test](../.github/workflows/selection.yml) isolates the earlier instruction from its experimental replacement.

The [coding exercise](code-tasks.md) includes all failed launches and incomplete responses. Use `codex-code` to compare both engines. A separate `codex-format` job with `qwen35-4b` uses the same Reflow worker for both prompt variants. Both retain the original exact answer requirement.

A reproduction on another CPU is a new study. Keep the Git revision, binary hashes, processor, exact model, request settings, arrival schedule, sampling bounds, current cache state and unmodified result log. The generator draws new values after configuration freeze. The [protocol](../research/SERVING.md) explains why a seed alone is insufficient to establish equal effective state. The [NVIDIA matrix](../research/NVIDIA.md) needs separate hardware.

## Numerical CPU probe

For the separate [library comparison](../research/PROTOCOL.md), build `research/cpu_probe.cpp` with C++17 and the headers and shared libraries from the [locked llama.cpp revision](../runtime/lock.json). Point `--backends` only to a trusted local CPU library directory. Match compiler architecture to the libraries. The archived Mac controls used the x86-64 Ollama libraries under Rosetta. Another build should have its own recorded hashes.

Use the licensed Qwen3 0.6B **Q4_K_M** blob with SHA-256 `7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa`. The earlier Q8_0 transfer cannot substitute for this separate historical control. With the probe, model and libraries under `work/`, set the hardware description to the actual test environment and use a new output name.

```sh
python3 -m research.replay_cpu --model work/Qwen3.gguf --probe work/cpu-probe \
  --backends work/lib --hardware "REPLACE WITH ACTUAL HARDWARE AND EXECUTION MODE" \
  --seed 669348915715545091 --threads split --policies prefix \
  --rounds 1 --integrity-runs 1 --timeout 900 --output work/clean.jsonl
python3 -m research.analyze work/clean.jsonl
```

This small replay compares token IDs and full-logit fingerprints with fresh contexts after interrupted prefill and decode, including a surviving request and prefix reuse. For a new comparative study, omit the seed, use three integrity runs and at least five paired rounds across `serial batched prefix chunked`. Include all incomplete phases and restart attempts. A second [integrity replay](../evidence/mac/recheck.jsonl) includes a surviving live request and the same seed. The [archived clean checkout](../evidence/mac/clean-commit) and its [raw replay](../evidence/mac/clean-mixed.jsonl) record an earlier revision.

## Offline simulation

The [scenario study](../research/SCENARIOS.md) uses a separate event simulator. Downloading weights, configuring a GPU, and running the desktop are unnecessary for this check. Open `evidence/simulation/results.html` in a local browser to switch between conditions and phases. No server or network connection is needed.

Run the following from a full checkout for exact re-execution. The summary rebuilds every tuning decision and both directions of every paired evaluation from the recorded seeds before printing results. It can take several minutes.

```sh
python3 -m research.sim_check
python3 -m unittest tests.test_simulation tests.test_sim_results tests.test_ownership tests.test_sensitivity
python3 -m research.sim_summary evidence/simulation/replays.jsonl
python3 -m research.sensitivity --check
python3 -m tools.result_view --check
```

The [TLA+ replay](../research/ownership/README.md) separately requires Java and the pinned checker. To generate a new experiment on unchanged sources, use a new output file in the ignored work directory.

```sh
mkdir -p work
python3 -m research.sim_study --write work/new-simulation.jsonl
python3 -m research.sim_summary work/new-simulation.jsonl
```

The [timing sensitivity check](../research/SENSITIVITY.md) verifies the original traces and reproduces four variations without retuning. It needs no hardware or network service.

To include intermediate grants when counting peak occupied pages, run `python3 -m research.pool_replay --all` on the published ledger. See [the corrected counts and independent controls](../research/POOLS.md).

Keep generated trials separate from the frozen publication. The [workflow](../.github/workflows/simulation.yml) replays the published data offline. Only an explicitly selected initial draw on a revision without a published ledger creates new inputs.
