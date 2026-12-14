# Does Reflow beat a configuration change in stock Magnitude?

**No repeatable gain.** With prompt reuse on, all 96 warm arrivals met their deadlines on both Reflow and unmodified Magnitude with trace sampling disabled. In the strongest fully matched comparison, job B with reuse on, the difference in timely tasks was zero in every cold and warm round. Reflow took 463 ms longer on average per warm request, with a paired 95% interval of 329 to 599 ms longer. This is one job. Job A had different outputs and cache counts.

[Protocol frozen before both draws](../research/SAMPLING.md) · [Regrade](../research/sampling.py) · [Source revision](https://github.com/nazeeh111/Reflow/tree/7a3d203b5a4f03e6cfe721b4b56a74d273849932)

| Ubuntu x86-64, four vCPUs | Observations | Distributions and comparisons |
| --- | --- | --- |
| [A · Intel Xeon 6975P-C](https://github.com/nazeeh111/Reflow/actions/runs/49257747777/job/151543624339) | [48 records](../evidence/serving/sampling-a.jsonl) | [Job A](../evidence/serving/sampling-a-summary.json) |
| [B · AMD EPYC 9V45](https://github.com/nazeeh111/Reflow/actions/runs/49257752681/job/151543639254) | [48 records](../evidence/serving/sampling-b.jsonl) | [Job B](../evidence/serving/sampling-b-summary.json) |

## What finished on time?

Both stock controls used the same executable. The second set only `OTEL_TRACES_SAMPLER=always_off`. The default provider targeted a closed loopback endpoint. Reflow used its authenticated native worker without that provider. No gateway or external interface participated. The 4B Q4_K_M weights, machine within each job, greedy settings, 4,096-token context, 256-token prefill, one planned conversation, calibration files and request bytes were fixed. Eight requests arrived in two waves of four separated by 300 ms. All six worker orders were represented. The cold clock started at the first scheduled request on a newly ready worker. Warm repeated that mix on the same process. Filesystem cache state was uncontrolled. This was a direct serving experiment, separate from Codex, model advice or GPU performance.

Each count below is out of 48. The intervals show changes in correct timely answers per eight-request burst, from 4,000 paired resamples of six entire bursts within each job. The primary control was sampling off with prompt reuse disabled. The per-job summaries also show every difference against default stock.

| Job | Reuse, phase | Default | Sampling off | Reflow | Reflow minus sampling off, 95% | Timely gains / losses |
| --- | --- | ---: | ---: | ---: | --- | ---: |
| A | Off, cold | 17 | 17 | 15 | [-0.67, 0.00] | 0 / 2 |
| A | Off, warm | 16 | 20 | 18 | [-1.33, 0.83] | 5 / 7 |
| A | On, cold | 39 | 45 | 46 | [-0.50, 1.00] | 2 / 1 |
| A | On, warm | 46 | 48 | 48 | [0.00, 0.00] | 0 / 0 |
| B | Off, cold | 6 | 6 | 6 | [-1.17, 1.17] | 4 / 4 |
| B | Off, warm | 9 | 6 | 7 | [-0.33, 0.67] | 3 / 2 |
| B | On, cold | 12 | 12 | 12 | [0.00, 0.00] | 0 / 0 |
| B | On, warm | 22 | 48 | 48 | [0.00, 0.00] | 0 / 0 |

The two jobs offered 384 requests to each arm. All 1,152 returned complete responses with usage. There were no rejections, timeouts, lost arrivals or resource violations. Deadlines were 12 s for text and JSON, 18 s for tools. The 583 late responses include all three incorrect answers.

| Worker | Correct | Late | Correct by deadline |
| --- | ---: | ---: | ---: |
| Default stock | 384 | 217 | 167 |
| Stock with sampling off | 383 | 182 | 202 |
| Reflow | 382 | 184 | 200 |

The three failures had the same question. In job B, round 4, request 0, with reuse disabled, the model returned 69 for 68 + 3. Reflow did this cold and warm. Unsampled stock did so warm. Default stock returned 71 both times. Each reported 313 input tokens, 3 generated tokens and zero cache hits. The mistaken replies took 27.626 s, 27.378 s and 25.504 s respectively. The original analysis retains all losses, even when neither response earned deadline credit. Against sampling off, Reflow gained 14 timely responses and lost 16. The aggregate difference cannot justify a change in the scheduler.

## How close were the controls?

Every input token count matched. The table counts matches between Reflow and stock with sampling off. Each column is out of 48 in that job and phase. The last column requires correct replies and all input, output, hash and reported hit counts to match for a pair. An output hash includes the text and parsed ordered calls. Unique, nonempty call IDs are checked separately. Equal counts do not prove identical tensors or scheduler state.

| Job | Reuse, phase | Cache hits | Output tokens | Output hash | Jointly matched |
| --- | --- | ---: | ---: | ---: | ---: |
| A | Off, cold | 48 | 44 | 44 | 44 |
| A | Off, warm | 48 | 44 | 44 | 44 |
| A | On, cold | 44 | 42 | 42 | 39 |
| A | On, warm | 46 | 45 | 45 | 44 |
| B | Off, cold | 48 | 47 | 46 | 46 |
| B | Off, warm | 48 | 46 | 46 | 45 |
| B | On, cold | 48 | 48 | 48 | 48 |
| B | On, warm | 48 | 48 | 48 | 48 |

Mean time differences are withheld when any pair in that cell fails to match. On B with reuse, cold time saved was 58 ms [−304, 475]. Warm time to first text or tool delta was 176 ms longer [22, 323]. Matching these cells cannot rescue a failed primary comparison. Each worker in each job passed three interrupted prefill and three interrupted decode checks, 36 controls in total. The next output and token counts matched an uninterrupted reference in all cases. This checks the observed outputs, without claiming numerical equivalence of all internal states.

## Latency and throughput

All latencies below are in seconds except dispatch. End-to-end time includes client dispatch, worker waiting, prefill and generation. No dedicated server queue header was available in these direct runs. Progress wait sums observed queued intervals and can include prefill. First means first text or tool delta. Gap measures consecutive delta events. Throughputs use the nearest-rank p50 of six whole-phase rates, the third value in ascending order. See the linked summaries for full tails, including p99 and distributions of credited tasks per second.

| Job | Reuse, phase | Worker | Dispatch p95 ms | Progress p95 | First p95 | Gap p95 | End p50 | End p95 | End p99 | Replies/s | Tokens/s |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | Off, cold | Default | 1.364 | 1.732 | 16.593 | 1.614 | 13.650 | 20.328 | 20.509 | 0.395 | 4.072 |
| A | Off, cold | Sampling off | 2.056 | 1.541 | 15.125 | 1.624 | 14.195 | 18.840 | 19.200 | 0.425 | 4.283 |
| A | Off, cold | Reflow | 3.515 | 1.558 | 15.746 | 1.623 | 14.398 | 19.609 | 19.733 | 0.408 | 4.219 |
| A | Off, warm | Default | 1.244 | 1.500 | 16.084 | 1.632 | 13.616 | 20.021 | 20.281 | 0.400 | 4.202 |
| A | Off, warm | Sampling off | 0.962 | 1.494 | 15.965 | 1.636 | 14.250 | 19.597 | 19.897 | 0.421 | 4.353 |
| A | Off, warm | Reflow | 0.988 | 1.526 | 15.177 | 1.615 | 13.923 | 18.813 | 19.481 | 0.430 | 4.308 |
| A | On, cold | Default | 2.673 | 1.759 | 13.121 | 1.615 | 9.892 | 17.003 | 17.250 | 0.470 | 4.940 |
| A | On, cold | Sampling off | 2.309 | 1.496 | 12.689 | 1.607 | 10.033 | 16.482 | 17.158 | 0.489 | 5.096 |
| A | On, cold | Reflow | 2.182 | 1.482 | 12.253 | 1.616 | 9.942 | 16.024 | 16.945 | 0.521 | 5.535 |
| A | On, warm | Default | 1.004 | 1.545 | 13.113 | 1.625 | 8.069 | 16.716 | 17.120 | 0.479 | 5.057 |
| A | On, warm | Sampling off | 1.381 | 1.422 | 6.572 | 1.723 | 7.004 | 10.277 | 10.789 | 0.791 | 8.305 |
| A | On, warm | Reflow | 1.306 | 1.509 | 5.859 | 1.681 | 6.984 | 10.178 | 10.446 | 0.786 | 8.604 |
| B | Off, cold | Default | 1.129 | 3.367 | 28.918 | 1.670 | 26.295 | 32.906 | 33.334 | 0.257 | 2.721 |
| B | Off, cold | Sampling off | 1.889 | 3.068 | 26.549 | 1.669 | 25.431 | 30.549 | 30.656 | 0.262 | 2.814 |
| B | Off, cold | Reflow | 2.259 | 3.295 | 27.050 | 1.658 | 25.887 | 30.759 | 33.209 | 0.263 | 2.821 |
| B | Off, warm | Default | 2.259 | 3.183 | 27.076 | 1.713 | 25.577 | 31.117 | 31.757 | 0.257 | 2.823 |
| B | Off, warm | Sampling off | 1.353 | 3.042 | 26.371 | 1.712 | 25.497 | 30.304 | 30.661 | 0.264 | 2.817 |
| B | Off, warm | Reflow | 0.912 | 3.246 | 28.257 | 1.670 | 26.494 | 31.491 | 32.661 | 0.259 | 2.828 |
| B | On, cold | Default | 0.902 | 2.954 | 15.652 | 1.685 | 14.840 | 19.821 | 20.121 | 0.409 | 4.320 |
| B | On, cold | Sampling off | 2.121 | 2.995 | 16.373 | 1.660 | 14.610 | 20.397 | 20.696 | 0.393 | 4.325 |
| B | On, cold | Reflow | 1.453 | 2.906 | 15.907 | 1.623 | 14.887 | 19.880 | 20.181 | 0.403 | 4.386 |
| B | On, warm | Default | 0.919 | 3.298 | 18.481 | 1.641 | 12.307 | 22.030 | 22.173 | 0.358 | 3.932 |
| B | On, warm | Sampling off | 1.270 | 2.592 | 6.979 | 1.776 | 7.429 | 10.583 | 11.153 | 0.769 | 8.077 |
| B | On, warm | Reflow | 1.002 | 1.981 | 7.506 | 1.947 | 8.353 | 10.762 | 11.148 | 0.759 | 8.349 |

## What did it cost?

Preparing the common tuning snapshot took 179.57 s on A and 69.68 s on B. The two-second search parameter does not cap launch time. Interruption controls took a further 417.78 s and 543.01 s. Readiness also uses nearest-rank p50. Each total below includes 12 measured launches, both phases and shutdown, excluding the separate common preparation and controls. Memory is peak sampled process-tree RSS in decimal GB. The limits were 6 GiB, 250 ms maximum memory sampling gap and 50 ms host p99 wake delay. The table gives the maximum p99 across complete launch windows and phase monitors. Sampling can miss short peaks and shared pages can be counted more than once. There is no VRAM or tuning payback measurement.

| Job | Worker | Ready p50 s | Trial total s | Peak GB | Worst p99 wake ms | Identical final kernel directory |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A | Default | 6.763 | 544.31 | 4.759 | 2.61 | 12/12 |
| A | Sampling off | 6.763 | 490.64 | 4.749 | 2.22 | 12/12 |
| A | Reflow | 6.762 | 489.63 | 4.705 | 2.35 | 0/12 |
| B | Default | 9.016 | 753.86 | 4.749 | 2.04 | 12/12 |
| B | Sampling off | 9.016 | 680.41 | 4.705 | 1.99 | 12/12 |
| B | Reflow | 9.017 | 687.43 | 4.704 | 2.24 | 0/12 |

Both prepared worker digests and all 216 native memory snapshots were checked. Each showed one group place and one capacity. All 72 launches used verified private copies of the corresponding job's starting kernel files. On A and B the final Reflow directories had one additional file and unchanged total byte counts. Their manifest hashes changed. The original ledgers cannot identify that file. These kernel directories are distinct from the per-request KV cache. Neither file counts nor logical cache hits establish physically reclaimed bytes.

```sh
python3 -m research.sampling evidence/serving/sampling-a.jsonl evidence/serving/sampling-b.jsonl
```

A [separate diagnostic](variance.md) replays one wrong answer alone and inside its original eight-request burst. It also identifies the extra file on that host.
