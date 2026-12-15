# Matching both model requests in a disconnected Codex task

**72 correct answers, 36 by deadline, no gain in deadline credit.** Both prefill settings earned 18 of 18 on the Intel job and zero of 18 on the AMD job. All 36 task pairs matched on both forwarded request bodies and token counts. The earlier timing improvement did not repeat across hosts. Keep the 256-token default.

[Source 9588465](https://github.com/nazeeh111/Reflow/commit/9588465c7f960b02a083ba461734283eeb6c171e) · [Assignments](../evidence/qualification/codex-matched-dispatch.json) · [Workflow times](../evidence/qualification/codex-matched-workflow.json) · [Archive receipts](../evidence/qualification/codex-matched-records.json) · [Independent regrade](https://github.com/nazeeh111/Reflow/actions/runs/49515653893) · [Decision](../evidence/qualification/codex-matched-decision.json)

| Job | Host, four logical CPUs available | Original records | Recomputed summary | Kernel inventory files |
| --- | --- | --- | --- | ---: |
| [A](https://github.com/nazeeh111/Reflow/actions/runs/49501657995/job/152393376424) | Intel Xeon 6975P-C | [65 rows](../evidence/agent/codex-matched-a.jsonl) | [A](../evidence/agent/codex-matched-a-summary.json) | 960 |
| [B](https://github.com/nazeeh111/Reflow/actions/runs/49501678180/job/152393444341) | AMD EPYC 7763 | [65 rows](../evidence/agent/codex-matched-b.jsonl) | [B](../evidence/agent/codex-matched-b-summary.json) | 944 |

Both Linux jobs recorded both assignments before model preparation. Each skipped the build cache and recovered the same verified worker. In a network namespace with only loopback, the unprivileged Codex 0.177.1 client used the pinned Qwen3.5 4B Q4_K_M file and a read-only source copy. All four reference results agreed. The 24 deliberate prefill and decode interruptions passed. Kernel file hashes stayed fixed within each job but differed across jobs. The full identifiers are in each first row.

## How the requests were paired

The [earlier experiment](planner-greedy.md) matched the first model request in all 36 pairs. The second request differed in every pair. The [new protocol](../research/MATCHED_TURN.md) paired the first genuine tool-free request for each question and normalized the way the worker saw the live command result. This changes only the benchmark gateway.

Each Codex process had to run the planner, observe the answer and return the byte count. The [formatter](../research/matched_turn.py) replaced variable call identifiers consistently and removed volatile terminal metadata, free disk and disk margin from the worker's history. It preserved the actual command arguments, exit status and planner values. Each client still saw the live execution. The scorer independently checked the command, its observed KV value and the exact final answer. The separate [scripted preflight](../evidence/qualification/codex-wire.json) contributes no model results.

Both jobs used the same 18 questions, drawn after registering the original job IDs. They asked about longer contexts in the 16,385 to 28,672 range. The one, two and four slots in each triple are inputs to the planner. The 4B serving worker had one active slot and 32,768 context tokens throughout. Compare the prefill settings within a job. Both jobs alternated which setting started each of six rounds. The initial orders were opposite. Each launch used a copy of the host's prepared kernels and the same two-second kernel search setting. Each task had a fresh client profile. Filesystem caching and competing work were uncontrolled.

The gateway set temperature 0, top-p 1, seed 11 and a 512-token output limit. Creation and completion events echo the settings except for the seed. Its value is included in the outgoing request hash. Matching these records cannot establish identical internal computations.

## Scoring and clocks

The first task after readiness had 90 seconds and the two warm tasks had 60 seconds each. Task clocks include profile setup, queueing and local tool work. The first task starts at readiness. Subsequent tasks start when offered, after status checks on the preceding task. This is a sequential client, so wall-clock arrival times depend on prior replies. The “With launch” column also charges startup to the first task. Every late, wrong, rejected, incomplete or ineligible task earns zero. The [resource checks](../research/AGENT_STEPS.md) require a sampled process tree of at most 6 GiB, at most 250 ms between readings and at most 50 ms of p99 timer overshoot. The interruption checks are separate from timed arrivals.

| CPU · prefill | Completed | Correct | Eligible | First / 6 | Warm / 12 | Timely / 18 | With launch | Late | Cancelled | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 18 | 18 | 18 | 6 | 12 | 18 | 18 | 0 | 0 | 0 |
| A · 512 | 18 | 18 | 18 | 6 | 12 | 18 | 18 | 0 | 0 | 0 |
| B · 256 | 18 | 18 | 18 | 0 | 0 | 0 | 0 | 18 | 0 | 0 |
| B · 512 | 18 | 18 | 18 | 0 | 0 | 0 | 0 | 18 | 0 | 0 |

For each host the six paired credit differences were all zero. The 95% bootstrap interval and the exhaustive 97.5% interval were both [0, 0] credits per triple. Neither setting gained or displaced an answer. Charging the gap from each task’s finish to the next offer in the same launch to the preceding task also gave the same grades. The largest such gaps were 2.36 ms on A and 4.98 ms on B. There were no cancellations or rejections during timed work.

## Did the worker see the same inputs?

Each row covers 18 pairs. Original input refers to the incoming input array. Wire equality uses the SHA-256 of the whole serialized request after formatting. Usage compares token counts, including reported cached tokens. The last two columns require equality throughout both calls.

| Panel | First original input | First paired input and tools | First wire | First prompt and cache usage | All wires | All usage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 0 | 18 | 18 | 18 | 18 | 18 |
| B | 0 | 18 | 18 | 18 | 18 | 18 |

Every raw tool result differed within its pair. All command argument hashes, formatted result hashes and observed KV byte counts matched within pairs, with 18 distinct commands and results per job. The drawn contexts ranged from 16,888 to 27,946 tokens. All 144 calls arrived without explicit sampling fields and passed the benchmark controls. The first visible event was a tool argument on the first turn and text on the second. Matching within a job does not imply equality between machines. Even the total prompt token counts differed between jobs.

## Where the time went

The predeclared comparison measures admission to first nonempty fragment. It subtracts the gateway queue header from elapsed time since gateway entry. The [queue clock](../reflow/server.py#L293-L357) includes request parsing, benchmark formatting and any wait for admission. Negative changes mean earlier output at 512. For each turn, average the three paired changes in a round. The interval resamples six such averages 4,000 times with seed 313. The same resampling and all 46,656 ordered resamples of six round credit differences give the deadline intervals above.

| Job | Turn | Earlier at 512 / 18 | Mean change, ms | Paired 95%, ms |
| --- | --- | ---: | ---: | ---: |
| A | Tool arguments | 18 | −1,516 | [−1,661, −1,415] |
| A | Answer text | 18 | −567 | [−604, −534] |
| B | Tool arguments | 9 | +142 | [−42, +290] |
| B | Answer text | 12 | −46 | [−103, +13] |

Time after admission includes the worker call and gateway processing of its response. The clocks do not isolate a kernel. The [recount](../tests/test_planner_study.py) recomputes the time changes and intervals from both calls. On A the time saved came on tasks already within budget. On B both intervals include zero. Even subtracting both reported queue times leaves B’s closest task 7.568 seconds late. This is an arithmetic sensitivity check.

**Exploratory cache check.** At each setting on each host, five of the twelve warm tasks reported cached input tokens for the first call. Seven reported none. All five hits were on the third task in a triple, which asked about four slots. Both jobs and settings had hits in zero-based rounds 0, 1, 2, 4 and 5. The third task in round 3 missed. Task position, requested slots and prior history were not randomized independently. On B, the five used 990 or 991 cached tokens. Their average task times were 67.93 s at 256 and 67.90 s at 512. The other seven averaged 110.75 s and 110.43 s. The warm deadline was 60 s. The request histories differ between groups, so the gap cannot be attributed solely to prefix reuse. Each paired comparison used the same reported cache counts.

### End-to-end latency and throughput

Times below are seconds. Wall time sums [six intervals per setting](../research/agent_steps.py#L152-L181). Each starts after copying the prepared kernels, before spawning the worker, and ends after hashing the kernel inventory following shutdown. Inter-task checks are included. Preparation is separate. Rates use that wall time. For 18 submissions, nearest-rank p95 and p99 are the maximum.

| CPU · prefill | Launch p50 | Launch p95 | Task p50 | Task p95 | Task p99 | Wall | Offers/s | Completed/s | Credits/min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 11.053 | 11.305 | 25.776 | 26.377 | 26.377 | 506.808 | 0.036 | 0.036 | 2.131 |
| A · 512 | 11.314 | 11.323 | 23.435 | 24.040 | 24.040 | 470.393 | 0.038 | 0.038 | 2.296 |
| B · 256 | 16.559 | 16.571 | 109.987 | 111.394 | 111.394 | 1878.419 | 0.010 | 0.010 | 0.000 |
| B · 512 | 16.561 | 16.811 | 110.333 | 110.874 | 110.874 | 1879.636 | 0.010 | 0.010 | 0.000 |

### Responses streaming

Each row covers 36 calls. The first two columns after the setting count verified calls and tasks with full control evidence. The four latency columns are milliseconds. First delta and terminal run from gateway entry for a call. Gap is the largest interval between visible deltas in each call. Input, cached and output counts are tokens. Output/s includes launch and client time.

| CPU · prefill | Valid / seen | Verified tasks / 18 | Queue p95 | First delta p95 | Gap p95 | Terminal p95 | Input | Cached | Output | Output/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 36 / 36 | 18 | 1.201 | 11658.025 | 751.489 | 19199.496 | 63236 | 31579 | 1424 | 2.810 |
| A · 512 | 36 / 36 | 18 | 1.169 | 9875.014 | 755.752 | 17463.708 | 63236 | 31579 | 1424 | 3.027 |
| B · 256 | 36 / 36 | 18 | 1.652 | 64980.969 | 1435.555 | 79139.697 | 63020 | 31461 | 1424 | 0.758 |
| B · 512 | 36 / 36 | 18 | 1.690 | 65227.842 | 1443.629 | 79134.099 | 63020 | 31461 | 1424 | 0.758 |

### Setup and responsiveness

Peak is the largest sampled RSS of the [controller and descendants](../research/codex_pairs.py#L61-L85), including the gateway, worker, Codex CLI and tools. Shared pages may count more than once. Wake is the worst task p99 overshoot of the host timer. Preparation always ran 256 before 512, starting with an empty kernel directory and then building on it. The times include startup and interruption checks. They cannot estimate the cost difference between settings.

| CPU · prefill | Peak GiB | Wake p99 ms | Largest RSS gap ms | Resource failures | Preflight s |
| --- | ---: | ---: | ---: | ---: | ---: |
| A · 256 | 4.753 | 5.030 | 66.003 | 0 | 225.073 |
| A · 512 | 4.763 | 3.274 | 65.467 | 0 | 77.358 |
| B · 256 | 4.744 | 3.000 | 86.718 | 0 | 316.401 |
| B · 512 | 4.762 | 3.860 | 98.586 | 0 | 337.674 |

The comparison failed the deadline-improvement and cross-host inventory requirements. No tuning payback can be established. This is a comparison of two prefill limits for a specific agent task. It does not rank engines, isolate processor effects or say how a consumer GPU performs. Keep it separate from [ordinary Codex behavior](planner-steps.md), [direct worker trials](prefill.md) and the [simulator](simulation.md).

```sh
python3 -m research.agent_steps evidence/agent/codex-matched-a.jsonl
python3 -m research.agent_steps evidence/agent/codex-matched-b.jsonl
python3 -m unittest tests.test_planner_study tests.test_matched_turn
python3 -m research.receipts --history
```
