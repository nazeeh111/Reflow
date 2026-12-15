# Explicit decoding on the disconnected planner

**All 72 answers were correct. Of those, 63 met the deadline and resource limits.** Moving from 256 to 512 prefill tokens increased credits from 11 to 16 on the AMD machine. The Intel machine earned all 18 at each setting. Keep the current 256-token default. The [comparison rule](../research/GREEDY.md) required improvement on both hosts and identical evidence throughout each exchange.

This is a separate experiment from the [ordinary application runs](planner-steps.md). Those used the client's normal sampling path on different questions and hosts. The new results cannot attribute the difference in accuracy to decoding. The installed client and worker were unchanged.

## What ran

[Source c5dd17e](https://github.com/nazeeh111/Reflow/commit/c5dd17e32c65b826583bbadae98aedd7e733469d) · [Assignments](../evidence/qualification/codex-greedy-dispatch.json) · [Step times](../evidence/qualification/codex-greedy-workflow.json) · [Archive receipts](../evidence/qualification/codex-greedy-records.json) · [Independent regrade job](https://github.com/nazeeh111/Reflow/actions/runs/49491270294) · [Decision](../evidence/qualification/codex-greedy-decision.json)

| Job | Host, four logical CPUs each | Original records | Recomputed summary | Calibrated files |
| --- | --- | --- | --- | ---: |
| [A](https://github.com/nazeeh111/Reflow/actions/runs/49483639787/job/152333002231) | Intel Xeon 6975P-C | [65 rows](../evidence/agent/codex-greedy-a.jsonl) | [A](../evidence/agent/codex-greedy-a-summary.json) | 956 |
| [B](https://github.com/nazeeh111/Reflow/actions/runs/49483658694/job/152333064041) | AMD EPYC 9V74 | [65 rows](../evidence/agent/codex-greedy-b.jsonl) | [B](../evidence/agent/codex-greedy-b-summary.json) | 960 |

Both first-attempt jobs recorded both dispatches before preparing inputs. Each skipped the build cache, recovered one verified executable from the same Linux package and entered an unprivileged loopback-only namespace. Real Codex CLI 0.177.1 used the same Qwen3.5 4B Q4_K_M file and Magnitude-based Reflow CPU worker on Ubuntu 24.04. The digests are in the first line of each ledger. Each setting passed three prefill and three decode interruption checks per host. All four references matched. Kernel inventory hashes stayed fixed through the 12 measured launches per host. They differed between hosts.

Each job used the same 18 new planner questions. Contexts and rounded answers excluded all 42 earlier examples. These were new values in a known task family. Six triples asked Codex to run the local planner once in a read-only source copy and report the exact KV byte count. In each triple the requested planner concurrency was one, two, then four. The serving worker had one active slot, a 32,768-token context, FIFO queue and a two-second kernel search setting. Serving remained sequential. Each round reversed the previous order of the two caps. The jobs began in opposite orders. Every submission used a fresh client profile. Each launch began with a fresh server and a copy of its host's prepared kernels. Machine load and filesystem caches were uncontrolled.

## What qualified

Require the correct command, successful execution, observed planner result and exact subsequent reply. Require completion and matching control evidence throughout, plus a 6 GiB process-tree RSS budget, 250 ms maximum sampling gap and 50 ms p99 timer overshoot limit. First submissions had 90 s from readiness, including the client setup. Warm submissions had 60 s each, starting after the preceding result was recorded. Both include queueing and all tool work. The launch sensitivity also charges readiness to the first request. Cancellations and rejections below refer to the timed workload. The 24 deliberate interruption controls were separate.

| CPU · prefill | Completed | Correct | Eligible | First / 6 | Warm / 12 | Timely / 18 | With launch | Late | Cancelled | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 18 | 18 | 18 | 6 | 12 | 18 | 18 | 0 | 0 | 0 |
| A · 512 | 18 | 18 | 18 | 6 | 12 | 18 | 18 | 0 | 0 | 0 |
| B · 256 | 18 | 18 | 18 | 6 | 5 | 11 | 11 | 7 | 0 | 0 |
| B · 512 | 18 | 18 | 18 | 6 | 10 | 16 | 16 | 2 | 0 | 0 |

| Job | Round credit differences, 512 minus 256 | Paired 95% | Exhaustive 97.5% | Credits lost | Correct lost |
| --- | --- | --- | --- | ---: | ---: |
| A | 0, 0, 0, 0, 0, 0 | [0, 0] | [0, 0] | 0 | 0 |
| B | 0, 1, 1, 2, 1, 0 | [0.33, 1.33] | [0.17, 1.50] | 0 | 0 |

Intervals resample six paired launch triples on each host. The first uses 4,000 seed-313 bootstrap draws. The second uses all 46,656 ordered resamples. The five additional warm credits on B crossed the 60 s deadline with correct replies at both settings. Their 512 times ranged from 59.064 to 59.948 s. In an exploratory sensitivity check at 59 s, both settings would earn five warm credits on B. At 63 s both would earn twelve. The official deadlines stay fixed.

## Where the time went

All times in the next table are seconds except for rates. Total wall time sums six intervals per setting, starting before each worker spawn after staging kernels and ending after the inventory check following shutdown. Rates include that cost. For 18 tasks the nearest-rank p95 and p99 are both the maximum.

| CPU · prefill | Launch p50 | Launch p95 | Task p50 | Task p95 | Task p99 | Wall | Offers/s | Completed/s | Credits/min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 11.309 | 11.321 | 26.084 | 27.204 | 27.204 | 512.568 | 0.035 | 0.035 | 2.107 |
| A · 512 | 11.314 | 11.339 | 24.135 | 24.596 | 24.596 | 479.435 | 0.038 | 0.038 | 2.253 |
| B · 256 | 14.775 | 16.524 | 61.618 | 62.699 | 62.699 | 1102.250 | 0.016 | 0.016 | 0.599 |
| B · 512 | 14.745 | 15.788 | 59.064 | 60.440 | 60.440 | 1063.820 | 0.017 | 0.017 | 0.902 |

The job measured RSS across the process tree, which can count shared memory more than once and can miss short peaks. Wake is the highest p99 overshoot of a 50 ms host timer. Preparation includes worker startup and the interruption checks. It ran at 256 before 512 on both hosts and shared a kernel directory. The cost of tuning alone and its payback are unknown.

| CPU · prefill | Peak GiB | Wake p99 ms | Largest RSS gap ms | Resource failures | Preparation s |
| --- | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 4.754 | 3.708 | 67.005 | 0 | 225.151 |
| A · 512 | 4.764 | 3.778 | 68.534 | 0 | 77.818 |
| B · 256 | 4.753 | 2.665 | 74.399 | 0 | 210.488 |
| B · 512 | 4.769 | 2.590 | 71.962 | 0 | 197.146 |

The client recorded one successful command and a subsequent exact answer in every task. The event timer pooled nonempty text and tool argument fragments. It did not record the type of each fragment. The temporary research gateway set temperature 0, top-p 1, seed 11 and a cap of 512 tokens. All 144 incoming calls omitted these fields. All 144 forwarded calls had the specified settings. Both creation and completion events echoed temperature, top-p and the generation cap. The worker does not echo the seed. No per-token logits were observed in this test.

In the table below, queue, first visible text or argument delta, maximum inter-delta gap and terminal times are per-call p95 in milliseconds. Queue includes gateway parsing and admission. A fragment can contain several tokens. Token counts come from the worker. Output tokens per second divide by full wall time. A valid call has complete control and usage evidence. A verified task also has both requests linked to the expected command.

| CPU · prefill | Valid / seen | Verified tasks / 18 | Queue p95 | First delta p95 | Gap p95 | Terminal p95 | Input | Cached | Output | Output/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 36 / 36 | 18 | 1.203 | 11886.690 | 767.292 | 19327.402 | 64220 | 31448 | 1397 | 2.725 |
| A · 512 | 36 / 36 | 18 | 1.113 | 10057.448 | 786.226 | 17602.618 | 64220 | 31448 | 1397 | 2.914 |
| B · 256 | 36 / 36 | 18 | 1.392 | 34730.100 | 957.675 | 44015.899 | 64288 | 31484 | 1397 | 1.267 |
| B · 512 | 36 / 36 | 18 | 1.250 | 33058.951 | 963.756 | 42388.309 | 64283 | 31484 | 1397 | 1.313 |

## What matched

Counts below are pairs out of 18 on each host. The original CLI input arrays varied across processes. The gateway shared the first genuine tool-free request between caps after verifying the command, roles, model, tools and instructions. Both calls retained each client's own live tool history. The first wire column compares exact serialized request hashes. First usage compares input and cached token counts. All usage adds output counts on every turn.

| Panel | First original input | First paired input and tools | First wire | First prompt and cache usage | All wires | All usage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 0 | 18 | 18 | 18 | 0 | 8 |
| B | 0 | 18 | 18 | 18 | 0 | 5 |

Initial request bodies matched within each host. None matched across hosts, where B’s first inputs consistently had two more tokens. All second bodies differed within each host. Output and cache counts still matched throughout. In ten pairs on A and thirteen on B the second prompt token counts differed. Call identifiers can affect bytes, but the saved hashes alone cannot identify the source of each difference. No raw prompt, shell transcript, profile or model is published.

### Exploratory timing breakdown

This [additional analysis](../research/planner_parts.py) was specified after the observations. Values are mean milliseconds at 512 minus mean milliseconds at 256 over the 18 task pairs per host. Negative values mean less time at 512. The first three call components partition entry to completion of the first request. Second call measures entry through the completion event. Other time is the remaining task duration, including local tool work and gateway bookkeeping after completion. Small differences may reflect rounding.

| Job | Total task | First queue | Admission to first delta | Rest of first call | Second call | Other time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | -1853.68 | -0.10 | -1439.98 | +95.08 | -512.26 | +3.58 |
| B | -2031.36 | -0.01 | -1460.89 | +14.61 | -583.13 | -1.95 |

For every pair on both machines, the first visible delta arrived sooner after admission with the larger prefill step. The [round-resampled 95% intervals](../evidence/qualification/codex-greedy-breakdown.json) for the mean change were −1,574 to −1,327 ms on A and −1,714 to −1,208 ms on B. Queue differences averaged less than 1 ms. This identifies the largest timing difference in the matched first request. It includes all work up to the visible fragment and cannot isolate an individual kernel. The follow-up requests were unmatched. Neither panel met all conditions for changing the default. There was no comparison to stock Magnitude, another engine or a GPU in this experiment.

### What the five gains can tell us

Each of the five gains on B had zero reported cached tokens on the first call at both settings. Each had a one-token **difference** in the second prompt. None of the five pairs with equal usage throughout gained credit. As a sensitivity check, subtract only the observed first-delta lead from the 256-token task time. This gives 60.461, 60.012, 59.606, 59.931 and 60.459 s. Only two clear the 60 s limit. That arithmetic does not estimate what the other stages would do in a new run.

The measured task ends before the next status read and ledger flush. Total throughput includes these gaps. Charging each gap from task finish to the next offer to the preceding task would add 173.873 ms to one 59.872 s result. Under this alternative convention B would score 11 versus 15, with an exhaustive interval of [0, 1.33]. Both sensitivity checks are [recomputed from the original events](../tests/test_planner_study.py). Neither changes the registered score.

```sh
python3 -m research.agent_steps evidence/agent/codex-greedy-a.jsonl
python3 -m research.agent_steps evidence/agent/codex-greedy-b.jsonl
python3 -m research.planner_parts
python3 -m unittest tests.test_planner_study tests.test_greedy
```
