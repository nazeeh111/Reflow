# Can the local agent diagnose a comparison bug?

**Neither worker earned an exact answer in 64 offers.** Codex did read the source and reproduce the bug on 56 attempts. In all 56, the final message contained the correct ticket and function name. No verified reply ended in a slash followed by the right operator. The recorded checks cannot distinguish an incorrect operator from an otherwise correct solution presented in a different format. The task required all three fields, with no explanation. No partial credit was awarded.

[Question, code and scoring](../research/code_tasks.py) · [Frozen task design](../research/CODE.md) · [Job 1](../evidence/serving/code-1.jsonl) · [Job 2](../evidence/serving/code-2.jsonl) · [Job 1 statistics](../evidence/serving/code-1-summary.json) · [Job 2 statistics](../evidence/serving/code-2-summary.json)

## What Codex actually ran

Each job drew eight new Python modules. Each contained three predicates and exactly one wrong equality case. The harness ran the supplied check against both the broken file and the known repair before presenting the broken case to the agent. Codex had to read `limits.py`, run `python3 -B check.py`, and return the random ticket, the failing function name and a corrected Python comparison operator. The entire task ran in a read-only Codex session with Linux loopback as the only network interface. The benchmark never applied a generated repair. It retained hashes, counters and evidence of successful commands, with no agent transcript.

Each module went to both workers in balanced order. The cold task started the worker. The warm task repeated that module in a new Codex home on the same worker. The experiment used Codex 0.177.1 and Qwen3.5 4B Q4_K_M, 32,768 tokens, one conversation, 256 prefill tokens and greedy decoding with a 512-token limit on each Responses request. Both jobs matched worker and model hashes at [the same source revision](https://github.com/nazeeh111/Reflow/commit/f13d5ae392ee92025bed69a3f68eb2744e74aebb). The stock control was [Magnitude 7b6ee69](https://github.com/magnitudedev/magnitude/tree/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference). Its trace destination was a closed loopback port. The Reflow worker used the [overlay at that revision](https://github.com/nazeeh111/Reflow/blob/f13d5ae392ee92025bed69a3f68eb2744e74aebb/runtime/reflow.patch).

| Job | Processor | Logical CPUs | Preparation s | Kernel files | Changed snapshots / 16 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | AMD EPYC 9V45 96-Core Processor | 4 | 80.81 | 890 | 8 |
| 2 | AMD EPYC 9V45 96-Core Processor | 4 | 77.26 | 890 | 8 |

Both runners identified the same processor type. Each job prepared one stock kernel directory with a two-second search setting. Every trial started from its own verified copy. All eight Reflow copies in each job changed by the end of their two tasks. All eight stock copies were unchanged. This is file-level evidence. It cannot identify the executed kernels. The OS page cache was uncontrolled.

## All arrivals and failures

Each row covers **eight** tasks. The deadline was 90 seconds from launch cold or 60 seconds from invocation warm. Eligibility requires 10 GiB or less in sampled process tree RSS, no gap over 250 ms and host p99 wake delay at most 50 ms. Eligible attempts still need a verified session, two or more completed Responses calls, a correct answer, the required tool evidence and unchanged files. All those conditions must hold by the deadline.

| Job, phase and arm | Read | Reproduced | Exact reply | Correct | Late | Eligible | Credited |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold Stock | 8 | 8 | 0 | 0 | 0 | 8 | 0 |
| 1 cold Reflow | 8 | 8 | 0 | 0 | 0 | 8 | 0 |
| 1 warm Stock | 8 | 8 | 0 | 0 | 0 | 8 | 0 |
| 1 warm Reflow | 8 | 8 | 0 | 0 | 0 | 8 | 0 |
| 2 cold Stock | 6 | 6 | 0 | 0 | 2 | 8 | 0 |
| 2 cold Reflow | 6 | 6 | 0 | 0 | 2 | 8 | 0 |
| 2 warm Stock | 6 | 6 | 0 | 0 | 2 | 8 | 0 |
| 2 warm Reflow | 6 | 6 | 0 | 0 | 2 | 8 | 0 |

In job 2, five invocations hit the 240-second process timeout. Three more ended in a recorded `ValueError`. Those three records lack usable final-answer evidence. Each of the eight had a final HTTP 200 response without a recorded positive output count. All eight were late. The grader kept them in the denominator and withheld job 2's paired intervals. No job was repeated to replace these failures. The three errors cannot be assigned a specific cause from the retained records.

The two jobs together recorded 352 Responses calls. All received HTTP 200 and a queue measurement. Eight lacked a recorded output count, including three with no first delta. No call was rejected. These figures count observed calls at the gateway. They do not imply 352 successful responses.

## Timing and resources

| Job, phase and arm | Task p50 s | Task p95 s | Queue p95 ms | First delta p95 s | Median tokens/s | Max RSS GiB | Max p99 wake ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold Stock | 57.41 | 75.11 | 0.945 | 23.070 | 1.57 | 4.165 | 2.27 |
| 1 cold Reflow | 62.12 | 69.50 | 0.968 | 22.306 | 2.62 | 4.163 | 2.15 |
| 1 warm Stock | 20.07 | 41.74 | 0.992 | 4.839 | 4.13 | 4.603 | 2.67 |
| 1 warm Reflow | 17.45 | 38.96 | 1.005 | 3.894 | 4.68 | 4.603 | 2.60 |
| 2 cold Stock | 64.36 | 258.47 | 1.493 | 20.882 | 2.58 | 4.837 | 2.24 |
| 2 cold Reflow | 59.03 | 253.40 | 1.474 | 19.925 | 2.78 | 4.845 | 2.27 |
| 2 warm Stock | 34.82 | 242.29 | 1.427 | 6.339 | 4.85 | 5.057 | 3.12 |
| 2 warm Reflow | 32.14 | 242.29 | 1.510 | 5.607 | 5.69 | 5.079 | 3.01 |

Task time includes the gateway queue, agent, shell tools, model calls and startup where applicable. The p95 over eight attempts is the maximum. Queue measures ingress through admission. First delta is the first observed text or function-argument delta event per call. Output throughput is the median of total generated tokens divided by full task time for attempts with complete positive counts on all calls. Failed and late offers remain in the task counts. The RSS monitor can double-count shared memory and miss peaks. Wake delay is a host timer. No VRAM was measured.

## What was matched?

| Job and phase | Gained | Lost | Lost correct | Mean change | 95% interval | First body | All bodies | Hit sequence |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold | 0 | 0 | 0 | 0.000 | [0.000, 0.000] | 8/8 | 0/8 | 1/8 |
| 1 warm | 0 | 0 | 0 | 0.000 | [0.000, 0.000] | 8/8 | 0/8 | 1/8 |
| 2 cold | 0 | 0 | 0 | 0.000 | — | 8/8 | 0/8 | 2/6 |
| 2 warm | 0 | 0 | 0 | 0.000 | — | 8/8 | 0/8 | 0/6 |

The first request bytes matched for all pairs after freezing the initial CLI context. No pair retained identical bytes across its entire request sequence. The last column counts matching realized prompt cache hit sequences among attempts with complete hit counts. Worker timing cannot be isolated when later inputs and cache state diverge.

Each interval estimates the mean change in credited tasks per pair from 4,000 resamples of eight paired modules, within the same job and phase. Job 1's zero-width intervals come from eight zero differences. They do not establish equivalent performance. The failures in job 2 leave no qualified repeat. No serving advantage, tuning payback or general coding reliability is established.

## Preserved startup failures

The [first startup job](../evidence/serving/code-startup-1.jsonl) and [second startup job](../evidence/serving/code-startup-2.jsonl) at [5efbd34](https://github.com/nazeeh111/Reflow/commit/5efbd3464b1474cdb3a611c4512998c512b41b4b) returned a success status yet recorded 64 failed offers before any model calls. They supply no evidence about model answers. A local reproduction found that the temporary profile wrote a key with mode 0644 under umask 022. The client rejected the file before launching Codex. The original logs only identify the exception class. The [fix](https://github.com/nazeeh111/Reflow/commit/f13d5ae392ee92025bed69a3f68eb2744e74aebb) creates the key as 0600 and fails the live comparison when required evidence is missing. The original inputs and failures are kept apart from the 64 subsequent offers.

## Offline regrading

Run the following from the full checkout. The newer scorer withholds intervals on the two zero-call jobs. Regrading needs no weights or account.

```sh
python3 -m research.code_tasks --output evidence/serving/code-startup-1.jsonl
python3 -m research.code_tasks --output evidence/serving/code-startup-2.jsonl
python3 -m research.code_tasks --output evidence/serving/code-1.jsonl
python3 -m research.code_tasks --output evidence/serving/code-2.jsonl
python3 -m unittest tests.test_code_tasks
```
