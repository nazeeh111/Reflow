# Would a 384-token step avoid the earlier losses?

**Keep the 256-token CPU default.** The intermediate step earned more timely answers in total than 256 and fewer than 512 on each binary. Some requests lost their credit. All 1,152 offered answers were correct. The output hashes did not always match. Neither the [earlier wrong answer](prefill.md) at 512 nor the [two failed launches](prefill.md#what-stopped-the-larger-launch) at 1,024 is erased by these new jobs.

[Frozen protocol](https://github.com/nazeeh111/Reflow/blob/1f16f98cc89c8f0208bf13d29761e2cf5e771ceb/research/PREFILL.md) · [Job A](https://github.com/nazeeh111/Reflow/actions/runs/49401876850/job/152053620805) · [Job B](https://github.com/nazeeh111/Reflow/actions/runs/49401900676/job/152053707968) · [Original assignment](../evidence/qualification/intermediate-dispatch.json) · [Reconciliation](https://github.com/nazeeh111/Reflow/actions/runs/49411727022) · [Decision](../evidence/qualification/intermediate-decision.json)

## What ran

The first two assigned jobs each reported four virtual CPUs on Intel Xeon 6975P-C. They could share underlying hardware. Both used the same verified Qwen3.5 4B Q4_K_M file, context 4,096, one planned conversation, default threads and greedy decoding. Stock means the pinned Magnitude binary with its trace sampler off. Both binaries ran directly inside an isolated loopback network. There was no application gateway. Each of the six settings began with the same kernel inventory within a job. Timed bursts disabled prompt reuse and reported zero cached tokens. The separate interruption controls explicitly enabled prompt caching. The filesystem cache was uncontrolled.

The two independent draws gave 96 distinct request bodies across twelve bursts. Every setting had the same scheduled arrivals within a burst. Actual client dispatch lag reached 5.97 ms. Worker admission order was unavailable. Two waves of four requests arrived 300 ms apart. The cold phase began after readiness. The warm phase repeated the burst on that process. Count from scheduled arrival through dispatch, waiting and completion. Deadlines were 12 seconds for text and JSON, 18 for tools. The observation cutoff stayed at 180 seconds. Every phase passed the 6 GiB sampled RSS, 50 ms wake, 250 ms memory sampling and 25 ms client dispatch limits.

| Job | Raw record and distributions | Common kernel setup | Integrity checks | Timed trials including launches | Peak tree GiB | Worst phase p99 wake ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A | [Requests](../evidence/serving/intermediate-a.jsonl) · [Summary](../evidence/serving/intermediate-a-summary.json) | 206.87 s | 852.52 s | 1,627.91 s | 4.138 | 2.00 |
| B | [Requests](../evidence/serving/intermediate-b.jsonl) · [Summary](../evidence/serving/intermediate-b-summary.json) | 209.19 s | 845.61 s | 1,641.45 s | 4.139 | 2.60 |

Each setting on each job passed three fresh reference, prefill and decode comparisons before the draw. The reference text hashes and token counts matched across settings and jobs. No request was rejected, timed out or went missing. The 629 timely answers and 523 late answers include both workers and all settings. No device memory was measured. No change met the conditions to estimate tuning payback.

## Cold and warm measurements

Entries show cold / warm. Each count is out of 48. Seconds to first visible delta and to completion include all waiting. Rates are the nearest-rank median over six bursts. The native worker did not expose queue duration. Its time to first progress includes work and cannot be substituted for queue time. The linked summaries retain dispatch delay, time to first progress, inter-event timing, incomplete work and sampled RSS.

| Job | Worker | Step | Timely | First p95 s | End p95 s | End p99 s | Tasks/s | Tokens/s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | Stock | 256 | 16 / 16 | 16.39 / 15.63 | 20.15 / 19.36 | 21.25 / 19.61 | 0.40 / 0.41 | 4.22 / 4.19 |
| A | Stock | 384 | 17 / 31 | 14.56 / 13.75 | 18.42 / 17.53 | 18.45 / 17.73 | 0.43 / 0.46 | 4.37 / 4.56 |
| A | Stock | 512 | 36 / 37 | 13.06 / 13.09 | 16.99 / 17.04 | 17.05 / 17.34 | 0.47 / 0.48 | 4.79 / 4.79 |
| A | Reflow | 256 | 16 / 15 | 15.78 / 15.68 | 19.73 / 19.65 | 20.03 / 19.76 | 0.41 / 0.41 | 4.16 / 4.28 |
| A | Reflow | 384 | 25 / 29 | 14.68 / 13.84 | 18.59 / 17.87 | 18.93 / 18.44 | 0.45 / 0.45 | 4.45 / 4.56 |
| A | Reflow | 512 | 36 / 36 | 13.26 / 13.09 | 17.24 / 17.01 | 17.51 / 17.30 | 0.46 / 0.47 | 4.80 / 4.83 |
| B | Stock | 256 | 16 / 17 | 16.48 / 15.68 | 20.37 / 19.54 | 20.99 / 20.07 | 0.41 / 0.41 | 4.10 / 4.18 |
| B | Stock | 384 | 25 / 29 | 14.33 / 13.94 | 18.20 / 17.77 | 19.03 / 18.67 | 0.44 / 0.45 | 4.41 / 4.50 |
| B | Stock | 512 | 36 / 36 | 13.38 / 13.55 | 17.20 / 17.45 | 17.33 / 17.75 | 0.46 / 0.46 | 4.65 / 4.75 |
| B | Reflow | 256 | 15 / 18 | 16.17 / 15.88 | 20.11 / 19.84 | 20.41 / 20.19 | 0.40 / 0.41 | 4.01 / 4.16 |
| B | Reflow | 384 | 23 / 32 | 14.42 / 13.85 | 18.35 / 17.91 | 18.81 / 18.62 | 0.44 / 0.46 | 4.58 / 4.64 |
| B | Reflow | 512 | 33 / 39 | 13.51 / 13.21 | 17.43 / 17.11 | 18.05 / 17.48 | 0.46 / 0.47 | 4.61 / 4.80 |

## Which requests changed?

Counts below sum both jobs and phases, with 48 offers per task family. Tool calls account for 33 of the 45 additional Reflow credits at 384 relative to 256. JSON remained the hardest deadline. Two Reflow JSON tasks made the deadline at each of those steps, with one gain and one loss. Even 512 earned just five JSON credits on Reflow and four on stock.

| Worker | Step | Short | Long | JSON | Tools | All / 192 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Stock | 256 | 48 | 17 | 0 | 0 | 65 |
| Stock | 384 | 48 | 21 | 1 | 32 | 102 |
| Stock | 512 | 48 | 45 | 4 | 48 | 145 |
| Reflow | 256 | 48 | 14 | 2 | 0 | 64 |
| Reflow | 384 | 48 | 26 | 2 | 33 | 109 |
| Reflow | 512 | 48 | 44 | 5 | 47 | 144 |

All compared input counts and reported cache counts matched. Relative to 256, changing to 384 on Reflow gained 49 timely answers, lost four and matched 180 of 192 output hashes. On stock it gained 42, lost five and matched 179. Relative to 512, the intermediate step on Reflow gained four, lost 39 and matched 180 outputs. On stock it gained two, lost 45 and matched 183 outputs. These are comparisons within a worker.

Comparing Reflow with stock at the same step, the paired timely differences totaled −1 at 256, +7 at 384 and −1 at 512. At 384 there were 20 gains and 13 losses. The two binaries matched 175, 182 and 185 of 192 output hashes respectively. The difference in hashes is sufficient to withhold a serving gain even though every answer passed the task-specific grader.

The [separate breakdown by job and phase](../evidence/qualification/intermediate-families.json) compares stock to Reflow at the same step. Each entry gives timely gains / losses on 48 offered requests. Every family had zero gains and zero losses in correctness.

| Step | Short text | Long text | JSON | Tools | Total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 256 | 0 / 0 | 3 / 6 | 2 / 0 | 0 / 0 | 5 / 6 |
| 384 | 0 / 0 | 10 / 5 | 2 / 1 | 8 / 7 | 20 / 13 |
| 512 | 0 / 0 | 3 / 4 | 2 / 1 | 0 / 1 | 5 / 6 |

## Where the JSON time went

This breakdown was chosen after seeing the results. Each row combines the 48 JSON requests on that setting. Every response had a 12-second deadline. Count an early miss if the first visible output arrived after the deadline. Count a later miss if the stream started on time but finished late. The categories do not overlap.

| Worker | Step | Late before first output | Late after first output | On time | Prompt p50 s | First p50 s | First to end p50 s | End p50 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Stock | 256 | 47 | 1 | 0 | 11.789 | 13.219 | 2.149 | 15.698 |
| Stock | 384 | 10 | 37 | 1 | 9.960 | 11.579 | 2.122 | 13.987 |
| Stock | 512 | 0 | 44 | 4 | 9.144 | 10.736 | 2.104 | 12.965 |
| Reflow | 256 | 46 | 0 | 2 | 12.241 | 13.362 | 2.107 | 15.744 |
| Reflow | 384 | 10 | 36 | 2 | 9.746 | 11.436 | 2.101 | 13.781 |
| Reflow | 512 | 0 | 43 | 5 | 9.111 | 10.728 | 2.128 | 13.015 |

At 512, both workers delivered every first delta in time. All 48 second-wave JSON requests across the two binaries still finished late. Further reducing time to first output could help, but a first-output target alone would mark every one of these failures a success.

Prompt time comes from the worker. First and end are client timings from scheduled arrival. First to end includes later decoding, streaming and completion work. Each statistic uses its own 24th ordered observation. The columns overlap and cannot be added. Neither waiting nor CPU execution time can be inferred by subtracting these medians.


## Uncertainty in the 384-token comparison

Each interval estimates the change in timely answers per burst of eight at 384 relative to the named step. Resample six whole matched bursts within each job and phase. The summaries include the paired 95% samples and the 97.5% intervals below. To qualify, the lower limits must exceed zero against both steps on both jobs and workers in both phases, with no loss of quality or timely credit and matching output. No setting qualifies.

| Job | Worker | Compared with | Cold 97.5% | Warm 97.5% |
| --- | --- | ---: | --- | --- |
| A | Stock | 256 | [-0.67, 1.17] | [2.00, 3.33] |
| A | Stock | 512 | [-4.00, -2.00] | [-1.50, -0.50] |
| A | Reflow | 256 | [-0.33, 3.00] | [1.50, 3.17] |
| A | Reflow | 512 | [-3.50, -0.50] | [-2.00, -0.50] |
| B | Stock | 256 | [0.17, 2.50] | [0.50, 3.17] |
| B | Stock | 512 | [-3.00, -0.83] | [-2.83, 0.00] |
| B | Reflow | 256 | [0.00, 2.83] | [1.17, 3.00] |
| B | Reflow | 512 | [-2.50, -0.83] | [-2.50, -0.17] |

The recorded prefill counts sample progress at intervals. At 384, 125 Reflow replies showed partial progress and 67 showed only zero. At 256, two Reflow replies had no sample. Missing observations cannot determine launch counts. This comparison cannot identify the cause of a particular late answer.

```sh
python3 -m research.prefill evidence/serving/intermediate-a.jsonl evidence/serving/intermediate-b.jsonl
python3 -m research.prefill_families
python3 -m unittest tests.test_qualification_records tests.test_prefill
```
