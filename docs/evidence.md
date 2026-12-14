# Evidence and remaining limits

The public acceptance unit is a correct task finished by its original deadline. [Acceptance criteria](acceptance.md) and [CPU protocol](../research/PROTOCOL.md) define denominators and gates.

The [follow-up report](validation.md) covers actual disconnected Codex file tasks, the paired instruction control, direct engine controls, launch costs, memory fit, timeouts and admission experiments on Linux. See the [replay instructions](REPLAY.md) for local checks and the [consumer GPU protocol](../research/NVIDIA.md) for the unmeasured device comparison.

The development machine is an Apple M4 with 32 GiB of unified memory and 10 cores. The available llama.cpp shared library was x86-64 under Rosetta. The local control used the CPU backend of that library and the existing Apache-2.0 Qwen3 0.6B Q4_K_M GGUF. It is not evidence for Magnitude, Apple GPU, NVIDIA or a native ARM build. Host load was very high and variable. Treat the initial traces as exploratory.

## Initial trace

The upstream simple example at llama.cpp aa16847d was compiled against its matching public headers, pointed at the installed CPU backends, and given explicit thread counts. A 24-token ChatML prompt requested the sum of 9 and 6. All three greedy runs exhausted a 12-token output limit mid-sentence. They count as failures. These times come from the context performance counters. Load time overlaps the first prompt evaluation and is not added separately.

| Decode / prefill threads | Prefill | Eleven decode steps | Total | Correct |
| --- | ---: | ---: | ---: | --- |
| 4 / 4 | 48.888 s | 155.959 s | 211.576 s | No |
| 1 / 1 | 106.707 s | 48.344 s | 159.039 s | No |
| 1 / 4 | 41.756 s | 55.904 s | 104.093 s | No |

Each trace reused ten computation graphs and reported no graph reallocations. This was a CPU trace, with no CUDA graph capture. The changing host load precludes a speed claim. The split setting was selected for further CPU controls. Reflow exposes explicit CPU limits. It leaves upstream defaults in place when none are provided. Three tuning runs consumed at least 474.708 seconds of reported context time. Payback remains unknown.

## Matched CPU serving

[Raw trials](../evidence/serving/paired.jsonl) · [Reconstructed statistics](../evidence/serving/summary.json) · [Run](https://github.com/nazeeh111/Reflow/actions/runs/48944184692) · [Protocol](../research/SERVING.md)

**Do not promote the performance changes.** On a Linux runner with four logical CPUs identified as Intel Xeon 6975P-C, the candidate lost one correct answer in each phase. In the last round, the text grader required `63` and received `63.0`. The exact-match rule was kept. Two additional JSON outputs differed in whitespace but passed the schema and value checks. No repeatable gain or tuning payback was established.

This run used the pinned Qwen3.5 0.8B Q4_K_M GGUF on both engines, dense KV, 4,096 tokens, greedy decoding and identical four-request bursts. Twelve configuration trials over two rounds took 1,289.774 seconds. Each trial includes cold and warm phases. Each configuration had its own kernel calibration history. Five new traces were drawn after the settings froze. Each phase has 40 scheduled single-turn requests. These are synthetic agent-style requests, distinct from the separate Codex file exercise.

| Setting | State | Correct by deadline | Failed | p95 first visible | p95 end to end | Median output tokens/s | Peak RSS |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Stock 128 selected | Cold | 35 | 5 | 4.13 s | 5.36 s | 16.43 | 1,519 MB |
| Stock 128 selected | Warm | 35 | 5 | 3.82 s | 4.38 s | 18.93 | 1,519 MB |
| Stock 256 fixed | Cold | 35 | 5 | 4.62 s | 5.17 s | 15.98 | 1,466 MB |
| Stock 256 fixed | Warm | 34 | 6 | 3.73 s | 4.21 s | 19.61 | 1,466 MB |
| Reflow 256 selected and fixed | Cold | 34 | 6 | 3.07 s | 4.13 s | 21.67 | 1,665 MB |
| Reflow 256 selected and fixed | Warm | 34 | 6 | 1.41 s | 2.54 s | 33.41 | 1,666 MB |

All test arrivals are included. No rejected or late requests were observed. All 30 timed phases met the 6 GiB group RSS and 50 ms p99 wake delay limits. The highest per-phase p99 delay was 3.01 ms or less. The group RSS sampler counts shared pages in each process. The [statistics](../evidence/serving/summary.json) include tails, throughput, startup, wake delays, observed prompt cache hits and client dispatch delays. The interval from queued to first progress can include prefill. The time to first token less native prompt time includes preprocessing. Neither isolates scheduler-only wait. End-to-end latency includes both.

For the selected settings, the five paired credit changes were 0, 0, 0, 0, −1 in each phase. The 95% paired bootstrap interval for the mean change was [−0.6, 0]. The fixed comparison yielded [−0.6, 0] cold and [−0.6, 0.6] warm. The fixed warm tie hides both a loss and a gain on different tasks. These intervals use 4,000 resamples of five pairs and have limited resolution. All 18 post-interruption comparisons against newly started direct workers passed, covering both partial prefill and visible decode. These tests establish output agreement on the controls. They do not measure instantaneous allocator reuse.

The [request walk-through](trace.md) maps client event timestamps to pinned source and separates reported prefill work from sampled progress. The [first isolated trace](../evidence/serving/first-trace.jsonl) ran on an AMD EPYC 9V74 host. Stock readiness took 137.54 s. The first request took 301.86 ms including 207.96 ms of prompt processing. Both direct builds and the application answered the hours-in-two-days question incorrectly twice. A [two-second search trace](../evidence/serving/short-trace.jsonl) used a different AMD CPU and cannot isolate tuning cost. It recorded 684,695,552 charged bytes at readiness and 734,257,152 after two turns on each engine. This includes context storage and spare capacity. Reclaimability was unobserved. In the selected CPU study, first loads with empty kernel caches took 168 to 294 seconds, while later loads typically took about three seconds. Kernel initialization deserves a controlled test.

The selected settings received 9,070 prompt tokens each per state. Native cache hits totaled 3,548 stock and 4,317 Reflow cold, then 6,453 and 8,172 warm. Reported cache counts differed on 8 of 40 cold requests and 9 of 40 warm requests. Stock 256 reused 2,729 and 5,910 tokens. The request that lost credit had zero cache hits in either arm. Timing differences cannot be assigned to the overlay.

This first ledger retains ordered parsed tool names and arguments but omits the generated IDs from 60 held-out tool results. The live decoder checked IDs during reconstruction. Independent reviewers cannot recheck the omitted IDs. Direct scheduler queue fields were unavailable in all 240 held-out rows. Exact output matching preserves text whitespace, including inside JSON text. Semantic schema grading parses the object. The [review record](review.md) describes the independent checks.

## Mac CPU controls

The [two-panel replication](fallback.md) records 640 more scheduled arrivals on new mixes. All four policies earned the same 96 of 160 credits. No task-level benefit was observed.

[Raw measurements](../evidence/mac/replay.jsonl) · [Statistics](../evidence/mac/summary.json) · [Control definitions](../research/PROTOCOL.md)

The M4 library control at the fixed split thread count completed five paired rounds per policy. Each column below covers 25 scheduled arrivals. The cold deadlines include process launch. The warm policy inherits only its own cold history. Each phase must stay within 2 GiB worker RSS and 150 ms p99 wake delay.

| Policy | Correct cold / warm | Credited cold / warm | Rejected cold / warm | Eligible phases cold / warm | Warm paired 95% interval vs serial |
| --- | ---: | ---: | ---: | ---: | ---: |
| Serial | 12 / 11 | 0 / 4 | 10 / 7 | 5 / 4 | [0, 0] |
| Batch of two | 7 / 8 | 0 / 0 | 11 / 10 | 2 / 3 | [−1.4, −0.2] |
| Exact prefix | 8 / 11 | 0 / 1 | 10 / 5 | 3 / 4 | [−1, −0.2] |
| Prefix and short chunks | 5 / 13 | 0 / 3 | 14 / 2 | 3 / 3 | [−1.2, 0.8] |

Serial earned the most deadline credit in the completed pairs. All 100 cold tasks were late. The p95 cold queue delay ranged from 196.8 to 363.5 seconds across policies. Interruptions, uneven load, actual reuse varying by round and divergent outcomes prevent a promotion. The ledger preserves five unpaired cold observations and ten interrupted arrivals with unknown latency, separately from 200 scheduled matched tasks. Among first attempts, serial warm instead recorded 9 correct with 3 credits and chunked cold recorded 4 correct with no credits. Other phase counts were unchanged. On first attempts, serial and chunked tied with three warm credits each. Missing results scored zero. All 153 comparisons across policy pairs where both completed the same task in the same round and phase matched on tokens, text and logit fingerprints. Differences in which requests completed are separate from numerical agreement.

The three integrity controls compared greedy tokens and full-logit fingerprints with fresh contexts after prefill and decode interruption, including a surviving live sequence and prefix reuse. They all passed.

## Verification boundaries

- Source overlays are checked against exact upstream input hashes. The first [native build](https://github.com/nazeeh111/Reflow/actions/runs/48937142078) passed on all three platforms and ran 231 upstream scheduler and serving tests on Linux.
- Gateway regression tests run actual HTTP bytes over local socket pairs with deterministic upstream fixtures. The live conformance utility requires real inference and scores failures.
- Recommendation quality has not been validated across machines. Memory fit is a planning estimate. Calibration requires the active weight digest, device and workload to match.
- No measured consumer NVIDIA runs, external-engine comparison or tested GPU memory saving is claimed. CPU observations supply no GPU estimate.
