# Consumer NVIDIA experiment

**No consumer GPU observation is included in this preview.** The development Mac has no GeForce. The hosted jobs used CPU workers. The preflight stopped at the missing `nvidia-smi` check. The following procedure, instrumentation and accounting fixtures cannot establish a speedup, fit guarantee or GPU memory saving.

## Fixed inputs

Use a dedicated Linux host with one visible GeForce. Record the GPU, driver, host CPU, physical RAM, power limit, software environment, clock conditions, display load, compiler and binary hashes. Keep every arm on this machine and avoid competing work. The program rejects other device classes and a VRAM budget larger than the reported capacity. The budgets in the example are illustrative limits for a test, not a measurement of how much hardware is required.

Build the [pinned engines](../runtime/README.md) together with `python3 tools/build.py --baseline --test`. Verify the CUDA backend is usable on the target. Put the licensed, exact `qwen35-08b` Q4_K_M GGUF and corresponding original tokenizer assets on local storage. Use a data-only tokenizer directory with `tokenizer.json`. Keep any [original model configuration](https://huggingface.co/Qwen/Qwen3.5-0.8B/blob/main/config.json) there as `config.json` for the explicit local Hugging Face configuration path. The harness hashes the directory and refuses code files, unrecognized extensions, symlinks and remote code registration. Verify provenance before use.

Prepare a trusted local Python environment containing vLLM 0.20.1 and matching CUDA libraries. [vLLM’s pinned GGUF guide](https://docs.vllm.ai/en/v0.20.1/features/quantization/gguf/) describes experimental single-file support. Actual support for the pinned model, quantization, tokenizer, tool parser, attention and graph modes must be demonstrated. No alternate checkpoint, quantization or remote package may replace a failed arm. A missing usable vLLM setting stops the comparison. No SGLang or TensorRT-LLM results are included.

## Replay

Work offline inside a private Linux network namespace with loopback up and no other network interfaces or routes. Run as an unprivileged user. The unmodified control has no authentication and targets a closed loopback trace endpoint. Never run it on shared networking. Use an empty private working directory for trial logs. Do not upload those logs. The example assumes this checkout is the current directory, local weights under `work/` and the verified Python environment active.

```sh
python3 -m research.nvidia \
  --stock build/stock-magnitude-engine --reflow reflow/bin/reflow-engine \
  --weights work/model.gguf --tokenizer work/tokenizer \
  --work work/device --output work/device.jsonl \
  --ram-mib 12288 --vram-mib 7168 --kv-mib 1024 \
  --context 4096 --concurrency 4 --rounds 5 --tune-rounds 2 --host-ms 50
python3 -m research.gpu_report work/device.jsonl
```

The [57 settings](nvidia.py) cover three upstream prefill choices, six overlay settings with one or several planned conversations and 48 vLLM settings. The latter cross two prefill limits, two sequence limits, two KV pool budgets, prefix reuse on or off and three execution modes. Those modes are eager, compiled with graphs disabled, and decode graph capture. The joint vLLM candidate combines graph capture and prefix reuse with tuned batching and KV capacity. These are static serving configurations. A joint advantage on this grid would still require separate attribution to the contributing changes.

Two tuning rounds in opposite order select eligible configurations. Startup errors and all-rejected configurations cannot win. Freeze the selections to disk before the new draws. For each finalist, compare greedy follow-up output and token counts on a fresh process with the result after interrupted prefill and decode. Repeat three times. Require an observed partial-prefill progress event to credit that boundary. A backend that lacks this signal receives a missing observation. A mismatch or missing decode evidence stops the run. No interrupted process enters a timed replay.

Use the same generated requests, contexts, greedy settings, arrivals and deadlines for each arm. Each cold run starts before launching a new process with new cache directories. Warm requests reuse only the cold history of that run. Filesystem caches are uncontrolled. Report every admission, rejection, wrong answer and late finish. A missing latency or absent queue signal is unknown. The monitor includes device-wide usage at about 200 ms intervals, group RSS and host wake delay. Gaps over one second invalidate credit. Sampling can miss transient peaks. Load, graph capture and compilation time are part of cold and full-trial cost. The [vLLM log](https://github.com/vllm-project/vllm/blob/v0.20.1/vllm/v1/worker/gpu_model_runner.py) reports rounded capture time and memory. Missing lines stay unknown. No rounded log value establishes physical reclaimability.

## Conditions for a claim

The report deliberately leaves the promotion flag false and payback unset. Check exact rendered token IDs, effective KV dtype, device placement, graph replays and fallback counts, queued work, actual transient peaks, semantic quality and numerical integrity independently. Equal text alone cannot verify all logits. Do not compare different effective prefixes as if cache state were matched. Include per-round differences, paired uncertainty, host limits and time spent tuning failed settings. Require a repeatable benefit without lost correct tasks or integrity failures. Apply the [same payback rule](SERVING.md) only to qualified pairs.

[The policy evaluator](control.py) exercises physical allocation ownership separately. One committed storage allocation may back several keys or graphs. Every owner must consent to retirement, with no live or in-flight users, confirmed device completion and actual releasability. Count new space only from a subsequent physical reading. Keep graph peaks, scratch, retained storage and KV growth distinct. Skip new capture when it would stall live work or cannot repay its cost. Recheck the observation, shape, addresses and allocation epoch before use. A mismatch quarantines the optimized profile and requires a fresh eager recomputation. The shipped engine keeps its own scheduler and memory ownership. The evaluator has no authority to modify live storage.

The [allocator tests](../tests/test_control.py) reject unknown or fractional byte readings and invalid completion flags. The evaluator copies each allocation and owner collection so later edits cannot silently change an earlier decision. A graph cannot replay into writable buffers sharing physical storage with any live owner. Completed read-only prefixes may still be shared. An idle and physically releasable allocation becomes a retirement candidate only. Even after retirement, the measured change in free space is the only new headroom. These are evaluator checks on constructed observations.
