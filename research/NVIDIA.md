# Consumer NVIDIA experiment

**No consumer GPU observation is included in this preview.** The development Mac has no GeForce. The hosted jobs used CPU workers. The preflight stopped at the missing `nvidia-smi` check. The following procedure, instrumentation and accounting fixtures cannot establish a speedup, fit guarantee or GPU memory saving.

## Fixed inputs

Use a dedicated Linux host with one visible GeForce. Record the GPU, driver, host CPU, physical RAM, power limit, software environment, clock conditions, display load, compiler and binary hashes. Keep every arm on this machine and avoid competing work. The program rejects other device classes and a VRAM budget larger than the reported capacity. The budgets in the example are illustrative limits for a test, not a measurement of how much hardware is required.

Keep the Apache-2.0 [Qwen3.5 0.8B Q4_K_M backbone](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/blob/main/Qwen3.5-0.8B-Q4_K_M.gguf) fixed at SHA-256 `bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517`. The application, upstream worker and vLLM must open exactly this local file. No alternate quantization or model can replace a failed arm. A missing usable vLLM setting stops the comparison. SGLang and TensorRT-LLM were studied as references only.

## What a CPU could verify

The [earlier vLLM 0.20.1 loader](https://github.com/vllm-project/vllm/blob/132765e3560659ff63ebd236203672e991b70e08/vllm/model_executor/model_loader/gguf_loader.py#L110-L205) would compare `qwen3_5` from [Qwen's configuration](https://huggingface.co/Qwen/Qwen3.5-0.8B/blob/2fc06364715b967f1860aea9cf38778875588b17/config.json) to [GGUF's `qwen35`](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/gguf-py/gguf/constants.py#L1638-L1688). Its special cases miss this name. The comparison now targets [vLLM 0.31.0](https://github.com/vllm-project/vllm/tree/db9527a46873454610df6dbedf79a36d6bf1a7f6) with [the Qwen3.5 adapter](https://github.com/vllm-project/vllm-gguf-plugin/blob/e2b8ad532b8b5ea175100202c30430c1d2b5e6a8/vllm_gguf_plugin/weights_adapter/qwen3_5.py#L185-L257). The plugin's [upstream test](https://github.com/vllm-project/vllm-gguf-plugin/blob/e2b8ad532b8b5ea175100202c30430c1d2b5e6a8/tests/test_multimodal_gguf.py#L103-L108) names this checkpoint.

Two disposable Ubuntu CPU jobs checked capacity, resumed the backbone at byte 65,536, verified both file hashes and read their tensor directories. They used the original [Qwen weight index](https://huggingface.co/Qwen/Qwen3.5-0.8B/blob/2fc06364715b967f1860aea9cf38778875588b17/model.safetensors.index.json). After isolation, [the check](../tools/check_gpu_inputs.py) parsed literal rename tables from the pinned adapter and reproduced the applicable substring and prefix steps in [WeightsMapper](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/model_executor/models/utils.py#L90-L150). No vLLM extension was compiled or imported.

The [first check failed](https://github.com/nazeeh111/Reflow/actions/runs/49225809338/job/151437823699). It found 473 matches, 15 missing names and one extra name. The [repeat](https://github.com/nazeeh111/Reflow/actions/runs/49226121825/job/151438857847) reproduced the same map and verified both differences against the source. All 320 text names matched. Plain decoding omits the exact 15-name multi-token prediction head. The 154 projector entries correspond to 153 tensors because the [adapter stacks two temporal slices](https://github.com/vllm-project/vllm-gguf-plugin/blob/e2b8ad532b8b5ea175100202c30430c1d2b5e6a8/vllm_gguf_plugin/weights_adapter/qwen3_5.py#L353-L369). The verifier requires the exact draft-name hash and both projection entries. [Both observations](../evidence/loader.json) are retained. Name coverage cannot establish numerical agreement, runtime imports, successful loading or GPU support.

## Prepare the hardware trial

Build both Magnitude binaries together with `python3 tools/build.py --baseline --test`. Verify CUDA availability on the target. Use a trusted isolated Python environment with vLLM 0.31.0 and the GGUF plugin built from commit `e2b8ad532b8b5ea175100202c30430c1d2b5e6a8` against the same PyTorch and CUDA installation. The [input guard](gpu_inputs.py) checks ten installed files and the plugin entry point. A release number alone cannot identify the adapter. The [vLLM CLI](https://docs.vllm.ai/en/v0.31.0/cli/serve/) runs with text-only inputs. The adapter still requires the separate [BF16 projector](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/blob/main/mmproj-BF16.gguf) for the publisher's full config. Only the vLLM loader receives that path. Keep its full cost in the trial, and check actual placement before comparing memory. The desktop never installs this file as a model.

During online preparation, use an empty private target after reviewing the publisher's license. This command checks CPU staging capacity at four slots, then obtains the pinned data and source files. It makes no device fit prediction. For a device estimate use `python3 -m reflow plan qwen35-08b --context 4096 --concurrency 4 --device cuda` before fetching on the intended host. That estimate covers Reflow only.

```sh
mkdir -p work
python3 -m tools.check_gpu_inputs work/inputs --prepare --accept-license Apache-2.0
```

## Replay

Work offline inside a private Linux network namespace with loopback up and no other network interfaces or routes. Run as an unprivileged user. The unmodified control has no authentication and targets a closed loopback trace endpoint. Never run it on shared networking. Use an empty private working directory for trial logs. Do not upload those logs. The example assumes this checkout is the current directory, local weights under `work/` and the verified Python environment active.

```sh
python3 -m tools.check_gpu_inputs work/inputs
python3 -m research.nvidia \
  --stock build/stock-magnitude-engine --reflow reflow/bin/reflow-engine \
  --weights work/inputs/profile/models/qwen35-08b/model.gguf \
  --projector work/inputs/mmproj-BF16.gguf --tokenizer work/inputs/tokenizer \
  --work work/device --output work/device.jsonl \
  --ram-mib 12288 --vram-mib 7168 --kv-mib 1024 \
  --context 4096 --concurrency 4 --rounds 5 --tune-rounds 2 --host-ms 50
python3 -m research.gpu_report work/device.jsonl
```

The [57 settings](nvidia.py) cover three upstream prefill choices, six overlay settings with one or several planned conversations and 48 vLLM settings. The latter cross two prefill limits, two sequence limits, two KV pool budgets, prefix reuse on or off and three execution modes. Those modes are eager, compiled with graphs disabled, and decode graph capture. The joint vLLM candidate combines graph capture and prefix reuse with tuned batching and KV capacity. These are static serving configurations. A joint advantage on this grid would still require separate attribution to the contributing changes.

Two tuning rounds in opposite order select eligible configurations. Startup errors and all-rejected configurations cannot win. Freeze the selections to disk before the new draws. For each finalist, use separate fresh processes for the reference, the prefill interruption and the decode interruption. Compare each greedy follow-up and its token counts with the reference. A terminal frame cannot qualify as interrupted. Repeat three times. Require an observed partial-prefill progress event to credit that boundary. A backend that lacks this signal receives a missing observation. A mismatch or missing decode evidence stops the run. No interrupted process enters a timed replay.

Use the same generated requests, contexts, greedy settings, arrivals and deadlines for each arm. The client caps simultaneous requests at the requested concurrency. Delayed arrivals retain their original timestamps, even if the worker is still starting up. Each cold run starts before launching a new process with new cache directories. Warm requests reuse only the cold history of that run. Filesystem caches are uncontrolled. Report every admission, rejection, wrong answer and late finish. A missing latency or absent queue signal is unknown. Unavailable offers earn zero and have no invented warm latency. The clock must cover startup and dispatch delay. The report checks raw rejections and separates the client delay, server queue header and queued-to-progress interval. The last can include prefill work. The monitor includes device-wide usage at about 200 ms intervals, group RSS and host wake delay. Recompute gaps, process and device peaks and host delay from the raw timestamped memory readings and wake samples. Gaps over one second invalidate credit. Missing readings before or after shutdown invalidate the pair. A failed final reading still leaves both sets of offers in the ledger. A surviving worker stops the run after the observations are written. Sampling can miss transient peaks. Load, graph capture and compilation time are part of cold and full-trial cost. The [vLLM log](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/v1/worker/gpu_model_runner.py#L6855) reports rounded capture time and memory. Missing lines stay unknown. No rounded log value establishes physical reclaimability.

## Conditions for a claim

The report deliberately leaves the promotion flag false and payback unset. Check exact rendered token IDs, effective KV dtype, device placement, graph replays and fallback counts, queued work, actual transient peaks, semantic quality and numerical integrity independently. Equal text alone cannot verify all logits. Do not compare different effective prefixes as if cache state were matched. Include per-round differences, paired uncertainty, host limits and time spent tuning failed settings. Require a repeatable benefit without lost correct tasks or integrity failures. Apply the [same payback rule](SERVING.md) only to qualified pairs.

[The policy evaluator](control.py) exercises physical allocation ownership separately. One committed storage allocation may back several keys or graphs. Every owner must consent to retirement, with no live or in-flight users, confirmed device completion and actual releasability. Count new space only from a subsequent physical reading. Keep graph peaks, scratch, retained storage and KV growth distinct. Skip new capture when it would stall live work or cannot repay its cost. Recheck the observation, shape, addresses and allocation epoch before use. A mismatch quarantines the optimized profile and requires a fresh eager recomputation. The shipped engine keeps its own scheduler and memory ownership. The evaluator has no authority to modify live storage.

The [allocator tests](../tests/test_control.py) reject unknown or fractional byte readings and invalid completion flags. The evaluator copies each allocation and owner collection so later edits cannot silently change an earlier decision. A graph cannot replay into writable buffers sharing physical storage with any live owner. Completed read-only prefixes may still be shared. An idle and physically releasable allocation becomes a retirement candidate only. Even after retirement, the measured change in free space is the only new headroom. These are evaluator checks on constructed observations.
