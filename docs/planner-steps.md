# Does a larger prefill step help a disconnected agent?

**Keep 256 tokens.** On the Xeon, increasing the step to 512 gained one timely answer in 18 matched attempts. On the EPYC, no task finished on time with either step. The larger step lost five correct answers on that host and recovered three others. Neither host established a repeatable gain.

## What the agent did

A real Codex CLI 0.177.1 process ran a read-only shell command against an isolated checkout of the 14 Reflow application modules. The command asks the planner for a memory estimate. Codex must read the output and return just the integer in the KV field. The grader independently computes that number. An exact answer requires one successful execution of the specified command followed by the right reply and at least two completed Responses calls. No retry earns credit.

The two [original jobs at this revision](../evidence/qualification/codex-steps-dispatch.json) drew 36 new planner contexts after preparation. The contexts and their correct byte counts were distinct and excluded both [previous exercises](project-check.md). Each task went to both settings. An earlier revision [failed the test suite before any submission](../research/AGENT_STEPS.md#the-first-two-panels-stopped-before-submission). Its 72 unstarted offers have a separate record and no credit.

Both jobs used Linux with four available logical CPUs and loopback as the only network interface. Each held the Qwen3.5 4B Q4_K_M weights, worker, two-second tuning option, 32,768-token context, one active slot and FIFO queue fixed. The only planned difference within a pair was the limit on prompt tokens processed at once. Each panel ran six paired rounds, alternating which setting ran first. Every launch started from a new copy of the same calibrated files on its host.

One launch served three tasks in sequence. The first requested a plan for one slot, the second for two and the third for four. The slot counts are arguments to the planner. Inference used one slot throughout. Each task got a new Codex profile. The deadlines were 90, 60 and 60 seconds, including client setup, calls, waits and profile reversal. The first clock began at authenticated readiness. The following two tasks were warm. Their different arguments and budgets prevent attributing a difference between first and warm answers to reuse alone.

## Outcomes

| Panel and CPU | Step | Completed / 18 | Correct / 18 | First timely / 6 | Warm timely / 12 | Total timely / 18 | Late | Responses finished / started |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [A · EPYC 7763](https://github.com/nazeeh111/Reflow/actions/runs/49461609705/job/152259790914) | 256 | 18 | 15 | 0 | 0 | 0 | 18 | 38 / 38 |
| A | 512 | 17 | 13 | 0 | 0 | 0 | 18 | 37 / 38 |
| [B · Xeon 6975P-C](https://github.com/nazeeh111/Reflow/actions/runs/49461744591/job/152260240961) | 256 | 18 | 16 | 5 | 11 | 16 | 0 | 36 / 36 |
| B | 512 | 18 | 17 | 5 | 12 | 17 | 0 | 36 / 36 |

Of 72 submissions, 71 completed, **61 were correct and 33 earned credit**. Seven had a verified planner result followed by an inexact final reply. Three produced multiple command events. On A, the first 512-step task of round four hit the 240-second process timeout. It took 240.361 seconds, with one cancellation. No server request was rejected. Answer time includes the timeout and any waiting. The records cannot separate internal queue time, token counts, inter-event times or cache hits for Codex.

| Panel | Step | Startup p50 s | Task p50 s | Task p95 s | Submitted / min | Completed / min | Credited / min | Peak RSS GiB | Worst wake p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 256 | 16.58 | 112.47 | 177.19 | 0.540 | 0.540 | 0 | 4.764 | 3.54 |
| A | 512 | 16.59 | 113.62 | 240.36 | 0.510 | 0.481 | 0 | 4.793 | 4.85 |
| B | 256 | 11.34 | 28.36 | 31.46 | 1.921 | 1.921 | 1.707 | 4.750 | 3.01 |
| B | 512 | 11.33 | 23.70 | 27.63 | 2.228 | 2.228 | 2.104 | 4.735 | 4.54 |

Rates use six intervals per setting. Each starts before spawning the worker after staging the calibration and ends after the inventory check following shutdown. Both p50 and p95 use nearest ranks. With 18 task times, p95 is the maximum. Charging startup against the first deadline changed no credits. All 72 task windows passed the 6 GiB process-tree RSS limit, 250 ms maximum sample gap, and 50 ms p99 timer overshoot limit. The timer samples host scheduling delay. It cannot measure desktop frame time. Filesystem cache state and host load were uncontrolled.

## Decision

The credit changes per triple were [0, 0, 0, 0, 0, 0] on A and [0, 1, 0, 0, 0, 0] on B. The 95% interval from 4,000 whole-round bootstrap draws with seed 313 and the 97.5% interval over all 46,656 ordered resamples both gave [0, 0] on A and [0, 0.5] on B. No timely answer was displaced. In [B’s only change in credit](../evidence/agent/codex-steps-b.jsonl#L18-L23), both commands returned 113,246,208 bytes for context 2,223 and four slots. The tasks finished in 31.457 and 19.189 seconds against a 60-second deadline. Only the 512-step final reply matched the expected integer. The extra credit came from correctness. The zero interval on A reflects a floor at which every submission was late.

Preparing both settings and their controls took 648.91 seconds on A and 326.63 on B, outside the timed launches. All 24 interruption follow-ups matched the reference digest and token counts. Each host retained its starting kernel inventory after every launch, but the inventories differed between hosts, with 944 files on A and 960 on B. The [predeclared criteria](../research/AGENT_STEPS.md) require matching inventories across both hosts, positive lower bounds and no lost correct answer. The inventory change, quality losses, timeout and uncertainty each rule out a recommendation. These are application measurements. They establish no engine speedup, tuning payback or GPU result.

## What the decoding check found

The [protocol](../research/AGENT_STEPS.md) requested greedy decoding. **These jobs do not qualify as a greedy comparison.** They ran the normal local Codex application path. The [0.177.1 request structure](https://github.com/openai/codex/blob/68bee04c62461278e97c4b88a9b04770aaa8539b/codex-rs/codex-api/src/common.rs#L408-L438) and [request constructor](https://github.com/openai/codex/blob/68bee04c62461278e97c4b88a9b04770aaa8539b/codex-rs/core/src/client.rs#L1407-L1427) omit temperature, top-p and seed. The [normal gateway](https://github.com/nazeeh111/Reflow/blob/bc6fa0f0e1e0f692557eb5bfb385b8acbed1b1cb/reflow/server.py#L265-L291) did not insert them. [Magnitude's Responses adapter](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/responses.rs#L1459-L1483) passes those options to the [sampler](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/sampling.rs#L8-L83). With those fields absent, it uses temperature 1, top-p 0.95, top-k 20 and a fresh seed. The ledgers lack per-call settings. A changed sampled answer can change task credit even if serving time is identical.

The [job chronology](../evidence/qualification/codex-steps-chronology.json) combines GitHub step times and local file metadata. Both first-dispatch IDs were recorded at 04:18 UTC on December 15, before either offline step finished. The two local result files arrived at 05:48 UTC. The local timestamps are supporting evidence without an independent signature. They do not measure arrival or queue times inside a task.

## Recompute

[Source](https://github.com/nazeeh111/Reflow/tree/bc6fa0f0e1e0f692557eb5bfb385b8acbed1b1cb) · [Panel A](../evidence/agent/codex-steps-a.jsonl) · [Panel B](../evidence/agent/codex-steps-b.jsonl) · [Job archive verification](https://github.com/nazeeh111/Reflow/actions/runs/49472904085/job/152297436232) · [Receipts](../evidence/qualification/codex-steps-records.json) · [Decision](../evidence/qualification/codex-steps-decision.json)

```sh
python3 -m research.agent_steps evidence/agent/codex-steps-a.jsonl
python3 -m research.agent_steps evidence/agent/codex-steps-b.jsonl
python3 -m unittest tests.test_planner_study tests.test_agent_steps
```
