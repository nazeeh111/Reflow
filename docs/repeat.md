# Does allowing repeated calls fix the omission?

On the same Qwen3.5 0.8B Q4_K_M CPU worker in each pair, **Windows went from 54 to 141 correct two-call responses out of 144. Mac went from 78 to 141 out of 144.** No prior correct result was lost. The Mac runners missed the responsiveness threshold in every round and earned zero credits. Median task time increased in each primary panel. This supports a narrowly scoped compatibility change. It supplies no evidence of faster serving.

[Decision rules](../research/REPEAT_CALLS.md) · [Frozen code](https://github.com/nazeeh111/Reflow/tree/88cb664d8f86d93501c5c78d0428b0a3ed4e4f7e) · [Single draw](https://github.com/nazeeh111/Reflow/actions/runs/49242408989/job/151491890267) · [Draw, installer controls and decision](../evidence/qualification/repeat-draw.json) · [Earlier unsuccessful instruction](platform.md)

## What changes for an API caller?

The gateway adds the following fixed system instruction on the [two measured worker hashes](../reflow/guidance.py) only.

> You may call the same function multiple times. Make every requested call.

It requires the exact model digest, CPU, Magnitude, context 4,096, one slot and 256-token prefill. The gateway reports the worker profile's eligibility in the `repeat_hint` field at `/reflow/status`. The request must be at most 1,024 bytes with one plain user turn, explicit temperature zero, streaming, reasoning disabled, a 128-token output allowance and mandatory use of a single function with one required integer and no additional properties. The caller must permit parallel calls. Messages selects the sole tool by name. Responses and Chat select required tool use. The same Messages rule applies to matching count requests.

Send `X-Reflow-Tool-Hint: off` to suppress it. Any value of this header bypasses the hint. Conversation history, caller instructions, competing output constraints, long inputs, other schemas and other builds retain their previous behavior. The [gateway tests](../tests/test_repeat_hint.py) compare forwarded bodies with every experimental pair. There is no answer inspection, inferred call count, tool execution, reordering, repair or retry. Clients must still check every proposed action, argument, ID and order.

## Four matched panels

One draw supplied the same new inputs to each operating system. A and B shared no function and argument tuple. The earlier 193 tuples were excluded. Each round used four questions on all three APIs. Each arm had six double-call requests, three single and three triple. The 12 primary rounds used fresh cache partitions. The first six rounds preceded the six interruption checks. The second six followed them on the same worker. The transfer round changed question wording, function and argument names and used the ordinary cache. It could block the change and could not improve the primary estimate.

The same [original packages](https://github.com/nazeeh111/Reflow/actions/runs/49231661688) were used throughout. The three-vCPU macOS 15.8.3 arm64 runners used two worker threads. The four-vCPU Windows Server 2025 x64 runners used the default. The jobs did not retain CPU model names. Each pair used the same session, greedy decoding, API, tool definition, choice and input. The system instruction and partition IDs differed. Requests were serial, with paired order alternating and question order shuffled. External network access was available. No tool actually ran.

| Job | Two calls, baseline → hint | Correct change, 97.5% | Credit change, 95% | Credit change, 97.5% | Eligible rounds |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Mac A](https://github.com/nazeeh111/Reflow/actions/runs/49242408989/job/151493328263) | 36 → 69 of 72 | [1.75, 3.75] | [0, 0] | [0, 0] | 0/13 |
| [Mac B](https://github.com/nazeeh111/Reflow/actions/runs/49242408989/job/151493328280) | 42 → 72 of 72 | [1.75, 3.00] | [0, 0] | [0, 0] | 0/13 |
| [Windows A](https://github.com/nazeeh111/Reflow/actions/runs/49242408989/job/151493328292) | 30 → 69 of 72 | [2.00, 4.50] | [2.25, 4.25] | [2.00, 4.50] | 13/13 |
| [Windows B](https://github.com/nazeeh111/Reflow/actions/runs/49242408989/job/151493328419) | 24 → 72 of 72 | [3.25, 5.00] | [3.25, 4.75] | [3.25, 5.00] | 13/13 |

The intervals refer to the mean change per round of six double-call offers. The 95% bootstrap uses 4,000 draws. The 97.5% intervals count all ordered resamples of 12 paired rounds by convolution. These are small samples of related prompts. The protocols share the same arguments. The platforms do not provide independent prompt replications.

Both arms passed every one and three-call primary case. All six residual errors under the hint were unchanged omissions in panel A. The Mac worker returned only 64 for `fetch_entry` on 64 followed by 61. Windows returned only 77 for 77 followed by 74. Each omission occurred on Chat Completions, Responses and Messages. No changed failure, rejection, incomplete stream or deadline miss occurred among 1,248 offers. Every transfer answer with the hint was correct. Without it Windows B missed three.

## Cost and coverage

| Panel | Worker ready s | Peak RSS GiB | Worst host p99 ms | Worst desktop p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Mac A | 203.28 | 1.290 | 151.36 | 151.96 |
| Mac B | 188.56 | 1.344 | 152.27 | 152.81 |
| Windows A | 107.52 | 1.216 | 18.85 | Unmeasured |
| Windows B | 85.44 | 1.228 | 28.33 | Unmeasured |

The 60-second request limit starts after readiness and includes queue and stream decoding. Each arm shares a round's service process-tree RSS and timer limits. All 52 rounds had sufficient samples and stayed below 3 GiB with gaps at most 500 ms. The 50 ms p99 overshoot limit applies to a host timer and, on Mac, a visible Tk client. The [idle Mac controls](platform.md) also missed the threshold. This leaves the cause unresolved. No VRAM or tuning payback was measured.

The primary rows below include all call lengths. The baseline is labeled isolated in the logs. The transfer rows on both sides used ordinary cache behavior. Rates divide offers or credits by summed request time within the indicated arm. They exclude setup, pauses between offers and the additional controls. The stream records do not establish token throughput or time to first token.

| Panel | Sample | Arm | Correct | Credit | p50 s | p95 s | p99 s | Queue p95 ms | Offers/s | Credit/s |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Mac A | Primary | Baseline | 108/144 | 0 | 5.81 | 9.11 | 11.95 | 1.377 | 0.167 | 0.000 |
| Mac A | Primary | Hint | 141/144 | 0 | 6.42 | 9.44 | 10.30 | 1.546 | 0.153 | 0.000 |
| Mac A | Transfer | Baseline | 12/12 | 0 | 4.30 | 7.76 | 7.76 | 1.649 | 0.216 | 0.000 |
| Mac A | Transfer | Hint | 12/12 | 0 | 4.56 | 7.38 | 7.38 | 2.260 | 0.210 | 0.000 |
| Mac B | Primary | Baseline | 114/144 | 0 | 5.98 | 9.89 | 12.21 | 1.516 | 0.157 | 0.000 |
| Mac B | Primary | Hint | 144/144 | 0 | 6.52 | 9.75 | 11.62 | 1.720 | 0.147 | 0.000 |
| Mac B | Transfer | Baseline | 12/12 | 0 | 4.19 | 7.21 | 7.21 | 0.539 | 0.219 | 0.000 |
| Mac B | Transfer | Hint | 12/12 | 0 | 4.70 | 8.95 | 8.95 | 0.609 | 0.193 | 0.000 |
| Windows A | Primary | Baseline | 102/144 | 102 | 5.50 | 9.23 | 9.30 | 0.304 | 0.158 | 0.112 |
| Windows A | Primary | Hint | 141/144 | 141 | 7.17 | 9.42 | 10.16 | 0.289 | 0.140 | 0.137 |
| Windows A | Transfer | Baseline | 12/12 | 12 | 5.05 | 9.36 | 9.36 | 12.984 | 0.162 | 0.162 |
| Windows A | Transfer | Hint | 12/12 | 12 | 5.26 | 9.58 | 9.58 | 0.251 | 0.157 | 0.157 |
| Windows B | Primary | Baseline | 96/144 | 96 | 2.17 | 4.69 | 6.77 | 0.226 | 0.331 | 0.220 |
| Windows B | Primary | Hint | 144/144 | 144 | 3.45 | 4.77 | 5.99 | 0.231 | 0.286 | 0.286 |
| Windows B | Transfer | Baseline | 9/12 | 9 | 2.30 | 4.81 | 4.81 | 0.212 | 0.348 | 0.261 |
| Windows B | Transfer | Hint | 12/12 | 12 | 2.90 | 4.89 | 4.89 | 0.196 | 0.306 | 0.306 |

## Qualification remains separate

All four job statuses are **failed**. The original installers still missed the second lookup on all three APIs in their first mixed Magnitude round after measurement. Each Mac job passed the prior 36 portable checks and 9 of 12 Magnitude checks. Each Windows job began on Magnitude and passed 9 of 12. The 24 remaining Magnitude checks per job were never reached. These diagnostics requested only the 0.8B model and ran the portable route only on macOS. All 24 additional prefill and decode interruptions passed. These observations are separate from the [first full rehearsal](qualification.md). Only a complete run on the updated installation can qualify that build.

Read the [four raw logs and their job receipts](../evidence/README.md). To recompute each panel, supply its individual ledger. To recompute the joint decision from the root of a checkout, run the following command.

```sh
python3 -m research.repeat_calls evidence/serving/repeat-mac-a.jsonl evidence/serving/repeat-mac-b.jsonl evidence/serving/repeat-windows-a.jsonl evidence/serving/repeat-windows-b.jsonl
```
