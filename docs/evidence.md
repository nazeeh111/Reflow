# Evidence and remaining limits

The public acceptance unit is a correct task finished by its original deadline. [Acceptance criteria](acceptance.md) and [CPU protocol](../research/PROTOCOL.md) define denominators and gates.

The development machine is an Apple M4 with 32 GiB of unified memory and 10 cores. The available llama.cpp shared library was x86-64 under Rosetta. The local control used the CPU backend of that library and the existing Apache-2.0 Qwen3 0.6B Q4_K_M GGUF. It is not evidence for Magnitude, Apple GPU, NVIDIA or a native ARM build. Host load was very high and variable. Treat the initial traces as exploratory.

## Initial trace

The upstream simple example at llama.cpp aa16847d was compiled against its matching public headers, pointed at the installed CPU backends, and given explicit thread counts. A 24-token ChatML prompt requested the sum of 9 and 6. All three greedy runs exhausted a 12-token output limit mid-sentence. They count as failures. These times come from the context performance counters. Load time overlaps the first prompt evaluation and is not added separately.

| Decode / prefill threads | Prefill | Eleven decode steps | Total | Correct |
| --- | ---: | ---: | ---: | --- |
| 4 / 4 | 48.888 s | 155.959 s | 211.576 s | No |
| 1 / 1 | 106.707 s | 48.344 s | 159.039 s | No |
| 1 / 4 | 41.756 s | 55.904 s | 104.093 s | No |

Each trace reused ten computation graphs and reported no graph reallocations. This was a CPU trace, with no CUDA graph capture. The changing host load precludes a speed claim. The split setting was selected for further CPU controls. Reflow exposes explicit CPU limits. It leaves upstream defaults in place when none are provided. Three tuning runs consumed at least 474.708 seconds of reported context time. Payback remains unknown.

## Verification boundaries

- The source overlay is checked against exact upstream input hashes. A source check does not establish a working native build.
- Gateway regression tests run actual HTTP bytes over local socket pairs with deterministic upstream fixtures. The live conformance utility requires real inference and scores failures.
- Recommendation quality has not been validated across machines. Memory fit is a planning estimate. Calibration requires the active weight digest, device and workload to match.
- No measured consumer NVIDIA runs, external-engine comparison, tested GPU memory saving, disconnected Codex task success or cross-platform qualification is claimed.
