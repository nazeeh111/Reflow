# What did a larger prefill step recover?

**More timely answers on both workers, with a quality regression on the stock control.** On the two four-vCPU Xeon 6975P-C jobs, moving from 256 to 512 tokens per step raised Reflow's correct on-time total from 65 to 146 of 192. Pinned Magnitude with trace sampling off went from 70 to 144 of 192. Neither setting is a Reflow serving advantage. The [predeclared comparison](https://github.com/nazeeh111/Reflow/blob/d3d72d542127f67e54cc91badfeff69028963190/research/PREFILL.md) qualified no change to the default.

| Ubuntu 24.04 | Original records | Recomputed distributions | Prepare kernels | Pre-draw checks | Timed launches |
| --- | --- | --- | ---: | ---: | ---: |
| [A](https://github.com/nazeeh111/Reflow/actions/runs/49276809239/job/151608993454) | [Raw A](../evidence/serving/prefill-a.jsonl) | [Summary A](../evidence/serving/prefill-a-summary.json) | 215.13 s | 863.54 s | 1,833.15 s |
| [B](https://github.com/nazeeh111/Reflow/actions/runs/49276813929/job/151609008901) | [Raw B](../evidence/serving/prefill-b.jsonl) | [Summary B](../evidence/serving/prefill-b-summary.json) | 211.47 s | 853.25 s | 1,800.51 s |

Each job used six new bursts with the same eight inputs on each of the six settings. The two binaries, Qwen3.5 4B Q4_K_M file, greedy settings, 4,096 context and one planned conversation stayed fixed. Every combination occupied each launch position once. Direct clients offered two waves of four arrivals 300 ms apart. One planned conversation is a worker memory setting. It did not serialize those arrivals. Cold started after readiness. Warm repeated the same burst on the same process. Every request reported zero prompt cache hits. No client-side admission policy or model recommendation participated.

## First results, including failures

Each pair of counts is cold / warm, each out of 48 per setting. The timing columns show first visible text or tool delta and total latency from the scheduled arrival in seconds. The throughput column is the median per-burst rate of generated tokens per second. Peak RAM is sampled process-tree RSS in decimal GB. The last column includes the largest launch p99 wake delay in milliseconds.

| Job | Worker | Step | Correct by deadline | Correct | p95 first | p95 finish | Tokens/s | Peak GB | Wake ms |
| --- | --- | ---: | --- | --- | --- | --- | --- | ---: | ---: |
| A | Stock | 128 | 12 / 12 | 48 / 48 | 22.81 / 22.48 | 26.65 / 26.38 | 3.11 / 3.08 | 4.44 | 1.66 |
| A | Stock | 256 | 16 / 17 | 48 / 48 | 15.91 / 16.08 | 19.75 / 19.93 | 4.23 / 4.21 | 4.44 | 1.18 |
| A | Stock | 512 | 35 / 37 | 48 / 48 | 13.42 / 13.09 | 17.31 / 17.18 | 4.77 / 4.82 | 4.24 | 1.40 |
| A | Reflow | 128 | 12 / 12 | 48 / 48 | 22.44 / 22.40 | 26.54 / 26.20 | 3.16 / 3.15 | 4.44 | 1.63 |
| A | Reflow | 256 | 15 / 17 | 48 / 48 | 16.03 / 16.09 | 19.93 / 19.95 | 4.18 / 4.25 | 4.44 | 1.42 |
| A | Reflow | 512 | 36 / 38 | 48 / 48 | 13.14 / 13.14 | 17.14 / 17.13 | 4.83 / 4.91 | 4.25 | 1.37 |
| B | Stock | 128 | 12 / 12 | 47 / 48 | 22.31 / 23.14 | 26.25 / 26.81 | 3.20 / 3.10 | 4.44 | 1.25 |
| B | Stock | 256 | 17 / 20 | 47 / 48 | 15.57 / 14.72 | 19.22 / 18.54 | 4.30 / 4.39 | 4.44 | 1.68 |
| B | Stock | 512 | 35 / 37 | 47 / 47 | 12.70 / 12.81 | 16.58 / 16.52 | 5.06 / 5.13 | 4.25 | 1.12 |
| B | Reflow | 128 | 12 / 12 | 48 / 48 | 22.09 / 22.31 | 25.98 / 26.08 | 3.28 / 3.11 | 4.44 | 1.67 |
| B | Reflow | 256 | 17 / 16 | 48 / 47 | 15.64 / 15.11 | 19.55 / 19.02 | 4.30 / 4.37 | 4.44 | 1.56 |
| B | Reflow | 512 | 36 / 36 | 48 / 47 | 13.09 / 12.59 | 16.78 / 16.50 | 4.93 / 5.03 | 4.18 | 1.41 |

All 1,152 arrivals completed. There were zero rejections, timeouts or missing responses. Of 1,146 correct answers, 521 earned credit. Of the 628 late responses, three were also wrong. All six errors occurred in job B's second draw, on the long request for 58 + 3. Each wrong answer was 59. The 12-second deadline applied to both text and JSON, with 18 seconds for the tool call. Queueing was charged from the original arrival. Native progress did not expose pure queue delay. The summaries show dispatch waiting and time from queued status to first progress separately. That second interval may include actual prefill.

## Why no change qualified

Whole-burst paired 97.5% intervals, in additional correct timely answers per eight offers, compare 512 with 256. These count all 46,656 ordered resamples of each set of six. The summaries also include 4,000-resample 95% intervals.

| Job | Worker | Cold | Warm | Lost correct | Lost timely |
| --- | --- | --- | --- | ---: | ---: |
| A | Stock | [2.50, 3.83] | [3.00, 3.83] | 0 | 1 |
| A | Reflow | [3.00, 4.00] | [3.00, 4.50] | 0 | 0 |
| B | Stock | [2.50, 3.50] | [2.17, 3.50] | 1 | 0 |
| B | Reflow | [2.50, 3.83] | [2.50, 4.17] | 0 | 0 |

In 384 paired 512-versus-256 requests, 28 output differences were JSON whitespace changes and one was a lost correct answer on stock. The protocol required identical output and token counts. Comparing Reflow directly to stock at 512, all four 95% intervals included zero, and Reflow lost three timely answers. Both jobs shared a processor model. The results cannot establish a gain on other hosts, a measurable payback or a GPU result.

Every launch started with the same per-job snapshot. Stock's final kernel directory matched that snapshot. Reflow's final directory had one more file. The [prior diagnostic](variance.md) identified a zero-byte lock entry on another machine. This study did not identify its extra file. All 72 prefill and decode interruptions agreed with a common fresh reference and every phase met the resource limits. These checks cannot prove identical logits or physical reclamation. Device memory was unmeasured.

## What remains slow

Reflow at 512 met deadlines on 48/48 short answers, 46/48 long text answers, 48/48 tool requests and **4/48 JSON responses** across the two jobs. Median JSON input length was 312 tokens. Median first delta time was 10.70 seconds and completion time was 13.04 seconds. Each four-request wave contained 995–999 tokens. The next [prospective experiment](../research/PREFILL.md#one-wave-per-step) tests 1,024 with new draws.

```sh
python3 -m research.prefill evidence/serving/prefill-a.jsonl evidence/serving/prefill-b.jsonl
python3 -m unittest tests.test_prefill
```

## Preparation failures before the 1,024 comparison

[Job A](https://github.com/nazeeh111/Reflow/actions/runs/49290241777/job/151655506082) and [job B](https://github.com/nazeeh111/Reflow/actions/runs/49290245444/job/151655518402) stopped in the test suite before any draw or inference. Both had nine import errors from a missing comma in the report exporter. The project test for a deadline miss also used an impossible count of 1,250 timer wakes in 61 seconds. Each job left six draws, 36 launches and 576 offers unstarted. The [setup failures](../evidence/qualification/wave-setup.json) contribute no credit or latency data.

[The repair](https://github.com/nazeeh111/Reflow/commit/ef6a0b213bf84c4642ed0164f5eb78a2ed10b094) checks the exporter and the clock tests before preparing weights. Both stopped ledgers now have export tests. The sampling rule, worker hashes, workloads, limits and contrasts were unchanged. The two corrected jobs retain all their outcomes.

## What stopped the larger launch

The corrected [Intel job](https://github.com/nazeeh111/Reflow/actions/runs/49291452240/job/151659685063) and [AMD job](https://github.com/nazeeh111/Reflow/actions/runs/49291456553/job/151659697927) each passed 372 tests. Both prepared the 256 and 512 settings. **Both failed during preparation at 1,024**, before the first input draw. The [independent log check](https://github.com/nazeeh111/Reflow/actions/runs/49391653599/job/152017206274) found the requested 1,024 and admitted 512 in the actual error from stock on each host.

| Original data | CPU, four logical processors | 256 preparation | 512 preparation | 1,024 | Unstarted offers |
| --- | --- | ---: | ---: | --- | ---: |
| [A](../evidence/serving/wave-a.jsonl) | Xeon 6975P-C | 184.37 s | 20.08 s | Refused | 576 |
| [B](../evidence/serving/wave-b.jsonl) | EPYC 9V45 | 70.61 s | 20.77 s | Refused | 576 |

There are no observations at 1,024 on Reflow and no measured throughput, model errors, launch duration for the failed setting or payback from these jobs. The six records preserve only the two manifests and four completed preparations. The larger comparison earned no credit. The schedule for all 72 unstarted launches is reconstructed in [summary A](../evidence/serving/wave-a-summary.json) and [summary B](../evidence/serving/wave-b-summary.json). The earlier setup failures are separate.

The [pinned admission check](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/src/planning.rs#L680-L692) rejects this setting independently of RAM. Reflow uses the same bound. Before the fix, an offline plan for the 4B model with a 4,096-token context, one slot, 16 GiB RAM and 1,024 prefill reported likely fit. The [planner](PLANNING.md) now rejects the setting before transfer. The 256 default stays unchanged.

```sh
python3 -m research.prefill evidence/serving/wave-a.jsonl evidence/serving/wave-b.jsonl
python3 -m reflow plan qwen35-4b --context 4096 --concurrency 1 --prefill 1024 --ram-mib 16384
```
