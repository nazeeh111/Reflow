# Can letting one request pass a late queue help?

**Keep FIFO as the default.** In a [fixed-service simulation](../research/BACKLOG.md), giving a request one chance to pass an already late queue increased on-time answers by five. On real requests it earned five extra credits against FIFO in the first job and tied FIFO at 3/96 in the second. Earliest deadline first was sometimes better. No tested policy won reliably without losses.

[Job A](https://github.com/nazeeh111/Reflow/actions/runs/49283068181/job/151630605916) · [Job B](https://github.com/nazeeh111/Reflow/actions/runs/49283073142/job/151630620714) · [Source at dispatch](https://github.com/nazeeh111/Reflow/blob/bf2368878a4027a045a4fb72868c8e77799c0b84/research/backlog_live.py)

## Real CPU arrivals

The two disconnected, four-vCPU Ubuntu jobs used the same Reflow worker, Qwen3.5 4B Q4_K_M weights, greedy decoding, context 4,096 and 256 prefill. One permit, one planned conversation and no prefix reuse. Six disjoint eight-request mixes per job were each sent through all three policies in counterbalanced order, with a cold and a warm burst per launch. Cold starts after readiness. Timers run from the scheduled arrival through dispatch, gateway queueing and completion. Text and JSON had 12 seconds, required tools had 18 seconds. All 576 answers were correct, none rejected or incomplete, and all paired outputs and token counts matched. All twelve interruption controls matched their fresh references.

Each cell with two numbers gives cold / warm. A credit requires a correct, timely answer in a valid window. A phase contains 48 arrivals per policy per job. Queue and total latencies are p95 in seconds. Throughput is the median across bursts, in generated tokens per second and completed requests per second. The [Intel](../evidence/serving/backlog-a-summary.json) and [AMD](../evidence/serving/backlog-b-summary.json) summaries include p99, time to first event, inter-event gaps, tardiness and the actual grant order.

| Data and policy | Credits / 48 | Queue | End to end | Tokens/s | Requests/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| [A](../evidence/serving/backlog-a.jsonl) · FIFO | 18 / 21 | 24.56 / 23.77 | 25.74 / 25.06 | 3.36 / 3.46 | 0.307 / 0.315 |
| A · Earliest deadline | 23 / 25 | 20.23 / 19.53 | 25.72 / 24.99 | 3.38 / 3.47 | 0.307 / 0.316 |
| A · One bypass | 19 / 25 | 24.53 / 23.82 | 25.75 / 25.01 | 3.37 / 3.45 | 0.306 / 0.315 |
| [B](../evidence/serving/backlog-b.jsonl) · FIFO | 2 / 1 | 101.61 / 101.18 | 116.88 / 116.40 | 0.75 / 0.75 | 0.068 / 0.069 |
| B · Earliest deadline | 1 / 1 | 94.18 / 93.33 | 117.20 / 116.56 | 0.75 / 0.75 | 0.068 / 0.068 |
| B · One bypass | 1 / 2 | 102.33 / 101.53 | 117.30 / 116.62 | 0.75 / 0.75 | 0.068 / 0.068 |

Job A ran on Xeon 6975P-C and B on EPYC 7763. In B, four of 36 bursts reached the gate in a different order from the scheduled one despite individual delays under 50 ms. Those 32 offers remain in the denominator with zero credit. B had 280 late completions across 288 requests. A had 157. The change in queue order does not shorten the actual model computation.

## What changed relative to FIFO?

Per eight-request burst, the exact 97.5% intervals for the candidate minus FIFO were [0, 0.50] cold and [0.17, 1] warm in A, and [−0.50, 0] cold and [0, 0.50] warm in B. The four warm gains in A survived the arrival-skew check. Both differences in B were on draw six. The candidate lost a cold credit when its arrivals reached the gate out of order. It gained a warm credit when FIFO had the order violation. All pairs with eligible arrival order in both arms tied in B. Neither difference identifies a policy effect. Against earliest deadline first the candidate lost ten cold and eleven warm credits in A, with intervals [−1, −0.17] and [−0.50, 0.50]. An increase in total credit can hide individual lost answers. Even earliest deadline first lost five cold and seven warm timely answers against FIFO in A.

Kernel preparation took 179.10 and 92.59 seconds. Interruption checks took 137.96 and 370.29 seconds. Across all launches, peak observed tree RSS rounded to 3,463 MiB and the highest whole-launch p99 host wake delay was 4.31 ms. Limits were 6 GiB and 50 ms. The tests sampled no VRAM. The result does not establish a tuning payback, a comparison with stock, an agent-level improvement or a change in the native scheduler.

```sh
python3 -m research.backlog_live evidence/serving/backlog-a.jsonl evidence/serving/backlog-b.jsonl
python3 -m unittest tests.test_backlog
```
