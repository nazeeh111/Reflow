# Checking native Apple CPU predictions after cancellation

**All four policies earned 94 of 160 possible credits.** The two native Apple M4 panels have 640 timed requests, 376 correct on time and 264 wrong. None were late or rejected. All 960 comparisons between completed policy pairs matched on decoded text, token IDs and the 64-bit fingerprint of every step's logit vector. No scheduling change qualified.

[Protocol before drawing](https://github.com/nazeeh111/Reflow/blob/88e561a7be7deb14efbf72b70f34366dda06228c/research/PROTOCOL.md) · [Draw](../evidence/mac/native/replication/draw.jsonl) · [Panel 1](../evidence/mac/native/replication/panel-1.jsonl) · [Panel 2](../evidence/mac/native/replication/panel-2.jsonl) · [Full report](../evidence/mac/native/replication/report.json)

## Why the first control stopped

The [native probe](../research/cpu_probe.cpp) tested two active sequences, interrupted one after a generated token entered KV, continued the other, and compared both with new processes. It also tried exact prefix reuse, then interrupted a partial prefill and checked the next reply. Both cancellations left zero retained positions and both subsequent starts had zero hits. In the [first run](../evidence/mac/native/default.jsonl) all 11 greedy tokens matched their references. Only 4 of 11 full numerical records matched. Both steps on the interrupted slot, all three on the surviving slot and both on the reused prefix differed. The post-cancellation replay and post-prefill checks matched. This is evidence of numerical sensitivity. It does not by itself establish cache corruption or physical RAM reclamation.

The [second probe](../evidence/mac/native/no-repack.jsonl) used the same five libraries. The only added line set `mp.use_extra_bufts = false`. All 11 observations matched. The recorder always hashes its original source file. To reproduce the modified binary's input use [the generated source](../research/apple_controls.py) with `source("plain")`, SHA-256 `54d7339b89a6b3195c24c3a8662f923a59e31300a052e510bc27da0a20daad29`. The second probe's binary digest differs from the first. A [third control](../evidence/mac/native/plain-library.jsonl) rebuilt the libraries with `GGML_CPU_REPACK=OFF` and used the original instrument. All three checks matched, 33 of 33. Only this build advanced to the timed panels. Six further pre-panel checks matched 66 of 66. A finite hash can miss a collision. These checks cover the recorded inputs.

**Turning off repacking changed one greedy prediction.** The matches above compare an active context with fresh references in the same configuration. Comparing the default probe's fresh references with the second probe changes all 11 fingerprints, covering seven distinct positions with some references reused. The third token of the surviving sequence after `2 + 2 = ` changed from 26243 (`Rightarrow`) to 1318 (`text`) in both the active and fresh runs. The initial digit stayed `4`. Neither the default worker's numerical behavior nor a production change can be validated by a match between policies on a different build. The application keeps the original CPU setting.

## Conditions and limitations

The probe used a 10-core Apple M4, 32 GiB of unified memory, native arm64, Accelerate and [llama.cpp at aa16847](https://github.com/ggml-org/llama.cpp/tree/aa16847d7c49c1094d076dc8e1cdd2413b485a98). It loaded a local Qwen3 0.6B Q4_K_M, SHA-256 `7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa`. The 0.6B catalog file uses Q8_0. Metal and CUDA were off. No Magnitude, agent, HTTP or device-memory measurement took part. The draw bound the probe, model and harness. Each panel checked the five library hashes against its own start. They also matched the earlier plain-library control. Filesystem caches were uncontrolled.

The two fresh panels exclude 22 development or prior mixtures. Of 1,429 candidate seeds, 1,427 were rejected before timing for overlapping or repeated mixtures. The sixteen accepted mixtures contain 31 distinct prompt strings. These short continuations repeat common prompts. The [earlier Rosetta results](fallback.md) use other draws and binaries. Cross-panel and cross-architecture times cannot isolate a serving gain.

Each panel alternated forward and reverse order for the four policies across eight rounds. A cold phase starts before process launch. A warm phase uses that process immediately after cold. Two 512-token slots use one decode and four prompt threads. Serial admits one request at a time. Batched admits two. Prefix can reuse matching tokens and recomputes at least the final prompt token. Chunked also caps prefill at four tokens per sequence. All 64 intended reuse phases exercised a prefix. Each comparison with Serial had eight paired credit differences of zero and a paired 95% bootstrap interval of [0, 0]. No payback can be estimated.

Each round offered the same five continuations at 0, 0, 120, 240 and 480 ms. Deadlines were 60, 90, 120, 150 and 180 seconds including all wait time. All 128 code completions and all 128 JSON completions were wrong. In the eighth round of panel 2 (index 7), every policy in both phases returned `6` for `2 + 3 = `. All other sums, related sums and sequences passed. The checks use one generated token for most tasks and two for JSON. They do not estimate success on long coding tasks.

## Recorded timing and resource use

Each row covers 40 requests. Wait, first token and completion are measured in seconds from scheduled arrival. Gaps between tokens use the eight JSON completions per row. Rates use nearest-rank p50, the fourth of eight sorted whole-round observations. RAM is the maximum lifetime worker RSS. Wake is the worst phase p99 overshoot of a 50 ms host timer. All 128 phases stayed within the 2 GiB and 150 ms limits. Full per-phase distributions are in the report.

Host load varied substantially. One-minute load ranged from 67.90 to 264.06 in the first panel and 59.23 to 76.63 in the second. Other work continued on the host. Preparation took 106.38 and 24.10 seconds and timed phases took 1,795.78 and 208.94 seconds respectively. The runs do not give an isolated estimate of throughput.

| Panel and phase | Policy | Credited | Wait p95 | First p95 | Finish p95 / p99 | Gap p95 ms | Tasks / tokens per s | RAM MiB | Wake ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold | Serial | 24 | 37.88 | 47.57 | 47.57 / 61.98 | 349.4 | 0.43 / 0.52 | 666.7 | 9.62 |
| 1 cold | Batched | 24 | 34.51 | 53.19 | 53.19 / 77.57 | 19831.1 | 0.36 / 0.43 | 667.3 | 13.52 |
| 1 cold | Prefix | 24 | 32.12 | 55.60 | 55.60 / 71.91 | 18498.1 | 0.13 / 0.16 | 666.9 | 20.29 |
| 1 cold | Chunked | 24 | 55.78 | 67.50 | 73.93 / 98.76 | 15253.9 | 0.08 / 0.09 | 668.5 | 25.45 |
| 1 warm | Serial | 24 | 27.50 | 39.73 | 39.73 / 48.49 | 446.2 | 0.28 / 0.33 | 666.8 | 16.33 |
| 1 warm | Batched | 24 | 37.44 | 57.44 | 57.44 / 75.66 | 20491.0 | 0.28 / 0.34 | 667.3 | 13.55 |
| 1 warm | Prefix | 24 | 34.98 | 58.53 | 58.53 / 79.26 | 28287.6 | 0.31 / 0.37 | 667.0 | 11.42 |
| 1 warm | Chunked | 24 | 42.13 | 69.52 | 69.52 / 70.14 | 19056.3 | 0.13 / 0.15 | 668.5 | 15.24 |
| 2 cold | Serial | 23 | 3.78 | 4.33 | 4.33 / 4.96 | 122.9 | 1.63 / 1.95 | 667.3 | 23.65 |
| 2 cold | Batched | 23 | 3.77 | 4.94 | 4.94 / 5.61 | 1416.7 | 1.28 / 1.54 | 667.3 | 6.16 |
| 2 cold | Prefix | 23 | 4.07 | 4.43 | 4.55 / 7.05 | 241.4 | 1.58 / 1.89 | 667.4 | 7.56 |
| 2 cold | Chunked | 23 | 3.48 | 4.74 | 4.74 / 4.98 | 468.2 | 1.55 / 1.85 | 667.9 | 10.39 |
| 2 warm | Serial | 23 | 2.44 | 3.12 | 3.12 / 5.64 | 103.9 | 1.82 / 2.18 | 667.3 | 8.77 |
| 2 warm | Batched | 23 | 1.99 | 3.22 | 3.34 / 3.97 | 1368.8 | 1.67 / 2.01 | 667.4 | 9.66 |
| 2 warm | Prefix | 23 | 3.33 | 3.85 | 3.85 / 6.48 | 537.9 | 2.54 / 3.05 | 667.4 | 9.06 |
| 2 warm | Chunked | 23 | 2.57 | 4.63 | 4.63 / 6.10 | 1358.8 | 1.38 / 1.66 | 668.0 | 6.74 |

## Check these results

From the project root, run the reader with Python 3.11 or newer. Verification uses only the saved results. No weight download or account is required.

```sh
python3 -m research.cpu_replication evidence/mac/native/replication
python3 -m unittest tests.test_replication tests.test_apple_controls
```

To run the instrument on a licensed local copy of these weights, use [the native build options](../research/apple_controls.py) with `GGML_CPU_REPACK=OFF` in place of `ON`. Use the original [probe](../research/cpu_probe.cpp), the matched dynamic libraries and the [two-panel invocation](../research/cpu_replication.py). The draw program excludes the earlier Rosetta panels. After publication a new draw may overlap the native panels here. Check overlap before describing it as fresh.

## Do the two catalog files behave the same way?

The [first assigned Apple job](https://github.com/nazeeh111/Reflow/actions/runs/49412607737/job/152091682207) used a virtual Apple M1 with three visible CPU cores on macOS 26.7.3. [Three earlier runs](../evidence/mac/native/unassigned.json) were canceled by the host without an assigned runner or any executed step. They are infrastructure failures. The successful collection workflow preserved all nine failed numerical controls.

[Original records](../evidence/mac/native/catalog.jsonl) · [Recounts](../evidence/mac/native/catalog-summary.json) · [Receipt](../evidence/mac/native/catalog-receipt.json) · [Archive readback](https://github.com/nazeeh111/Reflow/actions/runs/49412607737/job/152109538169) · [Frozen instrument](https://github.com/nazeeh111/Reflow/blob/1f16f98cc89c8f0208bf13d29761e2cf5e771ceb/research/apple_controls.py)

The two probes linked the same CPU libraries with Accelerate on and Metal off. Plain disabled extra buffer types when loading the GGUF. Each trial used two 512-token slots, one decode thread and four prefill threads. Three trials per setting gave the same counts and predictions. Counts in the first three result columns are **per trial**. Each full record includes the greedy token, its bytes, logit, end status, slot and a fingerprint of the numerical vector.

| Catalog file | CPU path | Greedy / 11 | Full records / 11 | Prefix tokens reused | Controls passed / 3 |
| --- | --- | ---: | ---: | ---: | ---: |
| Qwen3 0.6B Q8_0 | Default | 11 | 11 | 3 | 3 |
| Qwen3 0.6B Q8_0 | Plain | 11 | 6 | 3 | 0 |
| Qwen3.5 0.8B Q4_K_M | Default | 11 | 6 | 0 | 0 |
| Qwen3.5 0.8B Q4_K_M | Plain | 11 | 8 | 0 | 0 |

Across all 12 trials, 132 of 132 greedy tokens and 93 of 132 full records matched their fresh references within the same path. The Q8 plain and 0.8B default differences covered both interrupted tokens and all three survivor tokens. The 0.8B plain differences covered the second interrupted token and last two survivor tokens. All checks after a canceled decode or partial prefill matched exactly. All canceled slots were empty and reported zero post-cancellation hits.

The attempted prefix reuse on Qwen3.5 reported zero tokens. The [probe](../research/cpu_probe.cpp) resets the slot when it cannot establish the expected prefix boundary. Those fresh results matched but cannot demonstrate correct partial reuse. The logs do not identify an allocator or kernel as the cause. Across buffer settings, the fresh greedy predictions matched on each model and all 11 reference fingerprints differed. The local M4 Q4 outcome does not transfer to this Q8 file. These controls support keeping the default and testing exact builds individually. They do not certify portable concurrency on arbitrary inputs. No HTTP route, GPU memory or throughput comparison was involved.

```sh
python3 -m unittest tests.test_apple_controls
```

## Does cancellation itself change a prediction at the same batch shape?

**All 21 predictions made after the first removal matched normal finish at the same batch shape.** Twelve more predictions came before the two policies diverged. Against isolated fresh predictions, all 33 greedy token IDs matched but only 12 complete records matched. This fails the stricter numerical comparison. The result supports the tested sequence removal. It cannot certify equivalent predictions across different batch or prefix histories. Keep the worker settings unchanged.

The [predeclared control](https://github.com/nazeeh111/Reflow/tree/106f3b507c251cd5cfe6753de758f7307622dc7c/research/SLOT_MATH.md) used the same 14 static archive digests and local Q4_K_M model as the [two-slot handler test](native-api.md#can-a-cancelled-slot-be-reused-while-another-request-is-live). A separately linked instrument initialized a server context on the 10-core, 32 GiB Apple M4 with CPU only, default packing, two 4,096-token slots, a 512-token batch and microbatch, one decode thread and four prefill threads. The instrument checked those sizes and thread counts after loading. An initial readiness check issued no requests.

These 18 fresh processes ran three complete rounds of six controls each. The middle round reversed the order. The [instrument](../research/slot_context.cpp.in) used the [CPU probe](../research/cpu_probe.cpp) batch loop on the server's model-loading thread, before starting the event loop. It performed explicit sequence operations on known arithmetic prompts. No HTTP, streaming reader, handler cancellation or agent ran in this experiment. The [handler evidence](native-api.md) remains separate.

The cancellation arm removed the first sequence after it held seven positions. The second retained seven and continued. The comparison arm finished the first sequence normally and cleared it at the next admission. The same six prompt tokens were evaluated on readmission. Both arms then reused a three-token prefix, interrupted another prefill after two positions or ended it normally, and replayed the complete prompt. Both cancellation types left zero positions and yielded zero stale hits on all three repetitions.

| Checked positions | Predictions | Complete matches against normal finish | Token matches against isolated prompts | Complete matches against isolated prompts |
| --- | ---: | ---: | ---: | ---: |
| First slot, before cancellation | 6 | 6 | 6 | 0 |
| Surviving slot | 9 | 9 | 9 | 0 |
| New request after decode cancellation | 6 | 6 | 6 | 6 |
| Three-token prefix reuse | 6 | 6 | 6 | 0 |
| New request after prefill cancellation | 6 | 6 | 6 | 6 |

Each comparison checks the token ID, a piece digest, the top logit, end flag and a 64-bit fingerprint over every finite logit. A finite fingerprint can collide. The 22 repeated cancellation records in rounds two and three matched round one. In each round the initial two predictions per slot preceded any cancellation. All 12 such predictions across rounds differed numerically from the isolated ones. The 21 post-intervention comparisons include three survivor predictions, six after decode cancellation, six with a reused prefix and six after partial-prefill cancellation. The isolated split-prompt control supplied the same three-token suffix width as prefix reuse. All six token IDs matched and all six numerical records differed. Even without reuse or cancellation, the isolated split and whole prompts differed on all six numerical records. Their greedy tokens agreed. The first three positions had been computed under different conditions. These observations do not identify a specific kernel or a corrupted cache entry.

### Did clearing positions reduce resident memory?

The table gives changes in the instrument's resident set in KiB immediately around each operation, in round order. The normal-finish column retains the sequence until a later admission. RSS includes the whole process, including measurement overhead and unrelated pages. Positive changes cannot establish a leak. No device memory was measured.

| Operation | Cancel, KiB | Finish, KiB |
| --- | --- | --- |
| After decode | +160, +128, +112 | +64, +64, +64 |
| During prefill | +192, +160, +144 | +0, +80, +80 |

No cancellation showed an immediate RSS decrease. The accounting credits zero physically freed bytes. Peak child RSS across the launches was 1,351.70 MiB. Process lifetimes totaled 3,521.41 s under varying host load. Readiness accounted for 1,606.81 s and synchronized batch processing for 1,897.66 s. Each process clock covered both intervals. This is a correctness check with no performance score or tuning-payback estimate.

[Full observations](../evidence/mac/native/slot-math.jsonl) · [Recomputed comparison](../evidence/mac/native/slot-math-summary.json) · [Grader](../research/slot_math.py) · [Independent recount](../tests/test_slot_math.py)

```sh
python3 -m research.slot_math evidence/mac/native/slot-math.jsonl
python3 -m unittest tests.test_slot_math
```
