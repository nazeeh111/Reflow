# Consumer NVIDIA experiment

**No consumer GPU observation is included in this preview.** The development Mac has no GeForce. The hosted jobs used CPU workers. The preflight stopped at the missing `nvidia-smi` check. The following procedure, instrumentation and accounting fixtures cannot establish a speedup, fit guarantee or GPU memory saving.

## Fixed inputs

Use a dedicated Linux host with one visible GeForce. Record the GPU, driver, host CPU, physical RAM, power limit, software environment, clock conditions, display load, compiler and binary hashes. Keep every arm on this machine and avoid competing work. The program rejects other device classes and a VRAM budget larger than the reported capacity. The budgets in the example are illustrative limits for a test, not a measurement of how much hardware is required.

Keep the Apache-2.0 [Qwen3.5 0.8B Q4_K_M backbone](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/blob/main/Qwen3.5-0.8B-Q4_K_M.gguf) fixed at SHA-256 `bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517`. The application, upstream worker and vLLM must open exactly this local file. No alternate quantization or model can replace a failed arm. A missing usable vLLM setting stops the comparison. SGLang and TensorRT-LLM were studied as references only.

## What a CPU could verify

The [earlier vLLM 0.20.1 loader](https://github.com/vllm-project/vllm/blob/132765e3560659ff63ebd236203672e991b70e08/vllm/model_executor/model_loader/gguf_loader.py#L110-L205) would compare `qwen3_5` from [Qwen's configuration](https://huggingface.co/Qwen/Qwen3.5-0.8B/blob/2fc06364715b967f1860aea9cf38778875588b17/config.json) to [GGUF's `qwen35`](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/gguf-py/gguf/constants.py#L1638-L1688). Its special cases miss this name. The comparison now targets [vLLM 0.31.0](https://github.com/vllm-project/vllm/tree/db9527a46873454610df6dbedf79a36d6bf1a7f6) with [the Qwen3.5 adapter](https://github.com/vllm-project/vllm-gguf-plugin/blob/e2b8ad532b8b5ea175100202c30430c1d2b5e6a8/vllm_gguf_plugin/weights_adapter/qwen3_5.py#L185-L257). The plugin's [upstream test](https://github.com/vllm-project/vllm-gguf-plugin/blob/e2b8ad532b8b5ea175100202c30430c1d2b5e6a8/tests/test_multimodal_gguf.py#L103-L108) names this checkpoint.

Two disposable Ubuntu CPU jobs checked capacity, resumed the backbone at byte 65,536, verified both file hashes and read their tensor directories. They used the original [Qwen weight index](https://huggingface.co/Qwen/Qwen3.5-0.8B/blob/2fc06364715b967f1860aea9cf38778875588b17/model.safetensors.index.json). After isolation, [the check](../tools/check_gpu_inputs.py) parsed literal rename tables from the pinned adapter and reproduced the applicable substring and prefix steps in [WeightsMapper](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/model_executor/models/utils.py#L90-L150). No vLLM extension was compiled or imported.

The [first check failed](https://github.com/nazeeh111/Reflow/actions/runs/49225809338/job/151437823699). It found 473 matches, 15 missing names and one extra name. The [repeat](https://github.com/nazeeh111/Reflow/actions/runs/49226121825/job/151438857847) reproduced the same map and verified both differences against the source. All 320 text names matched. Plain decoding omits the exact 15-name multi-token prediction head. The 154 projector entries correspond to 153 tensors because the [adapter stacks two temporal slices](https://github.com/vllm-project/vllm-gguf-plugin/blob/e2b8ad532b8b5ea175100202c30430c1d2b5e6a8/vllm_gguf_plugin/weights_adapter/qwen3_5.py#L353-L369). The verifier requires the exact draft-name hash and both projection entries. [Both observations](../evidence/loader.json) are retained. Name coverage cannot establish numerical agreement, runtime imports, successful loading or GPU support.

## Why retain vLLM as the candidate?

The other two projects have useful scheduling and memory designs. For these exact weights, a separate [source check](alternate_inputs.py) found two reasons to withhold a head-to-head claim. The [record](../evidence/alternate-inputs.json) used the same publisher configuration identities as the [verified loader inputs](gpu_inputs.py). No SGLang or TensorRT-LLM process ran.

* At [this SGLang revision](https://github.com/sgl-project/sglang/blob/9a309d1e4d07e804dbed762ff2582f2ccf2c9a0c/python/sglang/srt/model_loader/loader.py#L3298-L3322), the GGUF name mapper tries a [custom builder](https://github.com/sgl-project/sglang/blob/9a309d1e4d07e804dbed762ff2582f2ccf2c9a0c/python/sglang/srt/model_loader/gguf_name_maps.py#L67-L72), then looks up the model type after a few aliases. The publisher's `qwen3_5` and `qwen3_5_text` match neither the custom builder nor the [pinned GGUF names](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/gguf-py/gguf/constants.py#L1687-L1688). That table uses `qwen35`. Passing either original type directly to this lookup would stop before tensor assignment. SGLang [does not pin the GGUF version here](https://github.com/sgl-project/sglang/blob/9a309d1e4d07e804dbed762ff2582f2ccf2c9a0c/python/pyproject.toml#L42). Another library, preprocessing step or model configuration could change this result.
* This [TensorRT-LLM checkpoint enum](https://github.com/NVIDIA/TensorRT-LLM/blob/5d0bb30d8dc9dc3831cc654052506bfd4b1cdddc/tensorrt_llm/checkpoint_format.py#L7-L13) lists no GGUF entry. The [custom registration path](https://github.com/NVIDIA/TensorRT-LLM/blob/5d0bb30d8dc9dc3831cc654052506bfd4b1cdddc/tensorrt_llm/llmapi/llm_args.py#L9815-L9826) could provide another route. No such loader was verified here.

To repeat the static check, place these exact source checkouts under one directory as `sglang`, `llama.cpp` and `TensorRT-LLM`. Run `python3 -m research.alternate_inputs PATH_TO_DIRECTORY`. The reader verifies five SHA-256 digests and inspects the relevant declarations without importing them. This narrows the input paths tested. It cannot rule out other builds or establish that the vLLM configuration actually runs. A converted model or a different quantization would be a separate comparison.

## Did the engines receive the same tokens?

An [offline CPU comparison](https://github.com/nazeeh111/Reflow/actions/runs/49246217708/job/151504720057) passed four Rust checks and **failed** its cross-implementation test. It exercised the real serving adapters and chat preparation in the pinned engine and patched build on eight public Chat Completions requests. Stock and Reflow produced identical rendered bytes and token IDs on all eight. Both rejected the separate combined tools and schema control. The pinned Transformers 5.10.4 tokenizer reproduced every native sequence when given the same text. Applied directly to each message list, the publisher's template matched only six. The two mandatory function calls each had 302 native tokens versus 288 reference tokens. The first 259 agreed.

The [native tool-choice formatter](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/chat/src/templates.rs#L209-L257) adds a required-call instruction. A [second isolated job](https://github.com/nazeeh111/Reflow/actions/runs/49262111628/job/151558461187) added that instruction to the reference formatter for these one-user requests. Both rendered text and token hashes then matched all eight cases. This special template is limited to the benchmark's required parallel tool cases. No prompt or model changed in the application. Neither job started vLLM or ran inference.

[Initial mismatches](../evidence/encoding.json) · [First control](../evidence/encoding-control.json) · [Recount](../tests/test_encoding.py) · [Experiment](../tools/encoding_control.py)

### Real vLLM HTTP rendering

The [vLLM rendering server](https://docs.vllm.ai/en/v0.31.0/cli/launch/render/) runs the [Chat Completions preprocessing path](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/entrypoints/scale_out/render/serving.py#L76-L138) on CPU. Two isolated Ubuntu jobs served the same data-only Qwen tokenizer over authenticated loopback. The [binary requirements](../tools/renderer-requirements.txt) include the [vLLM 0.31.0 CPU release](https://github.com/vllm-project/vllm/releases/tag/v0.31.0). The [resolution job](https://github.com/nazeeh111/Reflow/actions/runs/49265619101/job/151570464747) restricted the PyTorch index to the CPU packages after [missing hash metadata](https://github.com/nazeeh111/Reflow/actions/runs/49264705245) and [an unexpected mirror for Jinja](https://github.com/nazeeh111/Reflow/actions/runs/49265155127) stopped two earlier preparations.

| Job | Publisher template vs native | With native instruction | Decoding check |
| --- | ---: | ---: | --- |
| [First](https://github.com/nazeeh111/Reflow/actions/runs/49267183799/job/151575867354) | 6/8 | 8/8 | Failed on all 16 |
| [Receiver validation](https://github.com/nazeeh111/Reflow/actions/runs/49268933669/job/151581858005) | 6/8 | 8/8 | 16/16 plus both nondefault controls |

The first checker used a dictionary lookup and recorded a missing or null `top_p` as unknown. vLLM [omits default fields](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/sampling_params.py#L210-L255). The second run recorded field presence and validated each response with the [actual receiving request class](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/entrypoints/scale_out/token_in_token_out/protocol.py#L145-L208). The parser yielded temperature 0, top-p 1, seed 11 and a 96-token limit. Sending temperature 0.5 and top-p 0.875 returned both explicitly on each server. An explicit null or a contradictory value still fails.

The [device harness](nvidia.py) now writes the hash-verified benchmark template in each vLLM run directory. Every vLLM configuration uses it. The program checks both the publisher template and resulting file before launch and checks again after shutdown. The application, stock worker and Reflow worker receive no new formatting. The eight cases were fixed input checks. They provide no timing, kernel, memory, answer quality or GPU evidence.

[Initial evidence](../evidence/renderer-first.json) · [Validated receiver evidence](../evidence/renderer.json) · [Comparison code](../tools/renderer.py) · [Recount and negative tests](../tests/test_renderer.py)

### How far the CPU comparison reaches

The [domain check](https://github.com/nazeeh111/Reflow/actions/runs/49270786539/job/151588277299) compared the actual stock and patched native inputs to the vLLM HTTP renderer with the matched template. All **329 requests** had identical token ID sequences and the checked decoding values matched. The earlier eight sequence hashes also agreed. The 320 workload inputs cover every argument from 10 to 89 in each prompt family. The nine probes cover the follow-up, partial prefill and decode cases for three cache salts. These are public input checks. There were no generated answers and no benchmark draws in this job.

| Family | Requests | Input tokens |
| --- | ---: | ---: |
| Short answer | 80 | 25–26 |
| Long input | 80 | 289–290 |
| Structured JSON | 80 | 289 |
| Required tool | 80 | 302 |
| Follow-up | 3 | 130 |
| Interrupt during prefill | 3 | 2,122 |
| Interrupt during decode | 3 | 125 |

A [separate CPU job](https://github.com/nazeeh111/Reflow/actions/runs/49284105347/job/151634164057) sent all 48 vLLM command lines generated at concurrency four and a 1 GiB KV budget through the pinned [serve argument parser](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/entrypoints/launchers/cli_args.py) and the engine argument constructor. All 48 projections matched the requested model, decoding, graph, cache, batching and protocol options. Removing the tool parser failed validation. A 768 MiB KV override reached the engine argument object unchanged. This job instantiated no inference engine.

The jobs do not establish that a CUDA driver can load the GGUF, perform graph capture, allocate that KV pool, maintain the same precision or produce a correct result. The device run still has to verify live configurations, actual memory, graph use, response integrity and deadlines. An option accepted by an argument parser can be overridden or unsupported when the engine runs.

[Input ledger](../evidence/renderer-coverage.json) · [Argument ledger](../evidence/vllm-arguments.json) · [Input checker](../tools/renderer_coverage.py) · [Launch checker](../tools/verify_vllm_args.py)

```sh
python3 -m unittest tests.test_renderer tests.test_vllm_args
```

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

Before tuning, the harness checks that there are enough unused prompt values to draw the requested number of rounds. The current generator has 80 values for each of four families. At concurrency eight, the two training batches consume eight values per family. Eighteen test rounds of 16 requests are the theoretical limit there. The example uses five rounds. After the freeze each seed draws from each family's unused set without replacement. Regrading uses the same ordered history. A maximum-length test for each supported concurrency exhausts all 320 bodies and rejects another draw.

Two tuning rounds in opposite order select eligible configurations. Startup errors and all-rejected configurations cannot win. Freeze the selections to disk before the new draws. In addition to the tuned comparisons, keep stock and Reflow with the same default prefill and one planned conversation, plus Reflow with the selected stock prefill. For the best eligible joint vLLM configuration, keep its exact companions with just capture off, eager execution, prefix reuse off, or both capture and prefix reuse off. Change the prefill limit and KV budget separately. The slot control is a combined change. At four slots the graph sizes are 1, 2 and 4, while a single slot supports just 1. Do not attribute this difference to batching alone. A companion test requires its exact configuration to have passed the original preparation. An unavailable companion stays missing in the report. The best vLLM arm across all configurations is also compared to Reflow. Multiple labels may share one timed launch. The number of tuning configurations stays at 57. For each finalist, use separate fresh processes for the reference, the prefill interruption and the decode interruption. Compare each greedy follow-up and its token counts with the reference. A terminal frame cannot qualify as interrupted. Repeat three times. Require an observed partial-prefill progress event to credit that boundary. A backend that lacks this signal receives a missing observation. A mismatch or missing decode evidence stops the run. No interrupted process enters a timed replay.

Use the same generated requests, contexts, greedy settings, arrivals and deadlines for each arm. The client caps simultaneous requests at the requested concurrency. Delayed arrivals retain their original timestamps, even if the worker is still starting up. Each cold run starts before launching a new process with new cache directories. Warm requests reuse only the cold history of that run. Filesystem caches are uncontrolled. Report every admission, rejection, wrong answer and late finish. A missing latency or absent queue signal is unknown. Unavailable offers earn zero and have no invented warm latency. The clock must cover startup and dispatch delay. The report checks raw rejections and separates the client delay, server queue header and queued-to-progress interval. The last can include prefill work. The monitor includes device-wide usage at about 200 ms intervals, group RSS and host wake delay. Recompute gaps, process and device peaks and host delay from the raw timestamped memory readings and wake samples. A separate 50 ms host timer starts before worker launch in the cold phase and before monitoring the first warm request. Record every tick from the scheduled phase origin, including the closing interval. Reconstruct overshoot from the timestamp differences. The last partial wait contributes only if at least 50 ms elapsed. Require at least two complete waits, no gap over one second and coverage through the last memory observation. Whole replay time must include both complete monitoring intervals and the initial device observation. The initial reading is charged to the experiment before the arrival clock starts. Gaps over one second invalidate credit. Missing readings before or after shutdown invalidate the pair. A failed final reading still leaves both sets of offers in the ledger. A surviving worker or changed comparison template invalidates both phases and stops the run after recording all offers. Sampling can miss transient peaks. Load, graph capture and compilation time are part of cold and full-trial cost. The [vLLM log](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/v1/worker/gpu_model_runner.py#L6855) reports rounded capture time and memory. Missing lines stay unknown. No rounded log value establishes physical reclaimability.

## Conditions for a claim

The report leaves the promotion flag false and measured payback unset. The `whole_replay` section separately records conditional break-even counts and paired wall-time savings across cold and warm service including launch and shutdown. Divide the time for the entire 57-setting grid across all tuning rounds, including failures, by mean time saved per replay and round upward. Withhold this calculation unless every replay saves time, both phases improve credit in every round, all work completes on eligible measurements, no correct or timely answer is lost, and input, output, reported cache counts and output hashes match. The fresh reference and both interruption controls must agree across the compared arms in each repeat. A conditional count is an accounting check. It cannot confirm actual device payback. Check exact rendered token IDs, effective KV dtype, device placement, graph replays and fallback counts, queued work, actual transient peaks, semantic quality and numerical integrity independently. Equal text alone cannot verify all logits. Do not compare different effective prefixes as if cache state were matched. Include per-round differences, paired uncertainty, host limits and time spent tuning failed settings. Require a repeatable benefit without lost correct tasks or integrity failures. The [payback rule](SERVING.md) requires independent qualification of the pairs.

[The policy evaluator](control.py) exercises physical allocation ownership separately. One committed storage allocation may back several keys or graphs. Every owner must consent to retirement, with no live or in-flight users, confirmed device completion and actual releasability. Count new space only from a subsequent physical reading. Keep graph peaks, scratch, retained storage and KV growth distinct. Skip new capture when it would stall live work or cannot repay its cost. Recheck the observation, shape, addresses and allocation epoch before use. A mismatch quarantines the optimized profile and requires a fresh eager recomputation. The shipped engine keeps its own scheduler and memory ownership. The evaluator has no authority to modify live storage.

The [allocator tests](../tests/test_control.py) reject unknown or fractional byte readings and invalid completion flags. The evaluator copies each allocation and owner collection so later edits cannot silently change an earlier decision. A graph cannot replay into writable buffers sharing physical storage with any live owner. Completed read-only prefixes may still be shared. An idle and physically releasable allocation becomes a retirement candidate only. Even after retirement, the measured change in free space is the only new headroom. These are evaluator checks on constructed observations.
