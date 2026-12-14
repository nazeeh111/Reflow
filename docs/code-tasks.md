# Can the local agent diagnose a comparison bug?

**On the original prompt neither worker earned an exact answer in 64 offers.** Codex did read the source and reproduce the bug on 56 attempts. In all 56, the final message contained the correct ticket and function name. No verified reply ended in a slash followed by the right operator. The recorded checks cannot distinguish an incorrect operator from an otherwise correct solution presented in a different format. The task required all three fields, with no explanation. The grader stripped outer whitespace from the last completed agent message and hashed the remaining text. No partial credit was awarded.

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

## Format instructions and examples on a fixed worker

**Keep the original agent configuration.** In a separate experiment the complete expected answer appeared somewhere as a substring of the stripped reply in 19 of 32 attempts with additional instructions and examples, versus zero of 32 without. Eighteen of those 19 messages had multiple lines. Only one matched the required response exactly. That answer took 217.44 seconds, past its 90-second deadline. Neither arm earned any deadline credit. The examples were part of this experiment alone.

[Predeclared rules](../research/CODE.md#separate-prompt-experiment) · [Source revision](https://github.com/nazeeh111/Reflow/tree/0bb5a0fabed6bd22eb7141c63c4ff73a6015268d) · [First log](../evidence/serving/format-1.jsonl) · [Second log](../evidence/serving/format-2.jsonl) · [First summary](../evidence/serving/format-1-summary.json) · [Second summary](../evidence/serving/format-2-summary.json)

These jobs used the **same Reflow worker in both arms**. The plain arm used the original question. The arm labeled Examples appended a paragraph specifying the ticket length, separators and when to stop, with four unrelated examples, one per operator. This experiment cannot separate the effects of the instructions from the examples. The procedure, Codex executable, model file, greedy generation, deadlines and exact criteria were unchanged. The two jobs drew 16 fresh modules. None repeated any of the 32 modules in the earlier four jobs. Each new process started with a verified copy of that job's kernel files. All 32 copies retained their initial digest. This is separate from the prompt cache.

The first job ran on a Xeon Platinum 8573C with four logical CPUs and 143.25 seconds of shared preparation. The second ran on an EPYC 7763 with four logical CPUs and 93.59 seconds of preparation. All 64 attempts met the sampled resource limits. Four exceeded their deadlines on the first host and 28 did on the second. Two CLI invocations timed out on the first host. Another ended with invalid Codex events and no verified final reply. The first workflow correctly failed. Both jobs retained all arrivals.

| Job, phase and arm | Read | Reproduced | Exact reply | Correct | Late | Eligible | Credited |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold Plain | 7 | 7 | 0 | 0 | 1 | 8 | 0 |
| 1 cold Examples | 7 | 7 | 0 | 0 | 1 | 8 | 0 |
| 1 warm Plain | 8 | 8 | 0 | 0 | 1 | 8 | 0 |
| 1 warm Examples | 7 | 7 | 0 | 0 | 1 | 8 | 0 |
| 2 cold Plain | 8 | 8 | 0 | 0 | 8 | 8 | 0 |
| 2 cold Examples | 8 | 8 | 1 | 1 | 8 | 8 | 0 |
| 2 warm Plain | 8 | 8 | 0 | 0 | 5 | 8 | 0 |
| 2 warm Examples | 8 | 8 | 0 | 0 | 7 | 8 | 0 |

The 32 plain attempts are additional observations with the same question and worker as the 32 Reflow attempts in the stock comparison. The planner reports the original comparison separately.

All 304 Responses calls had status 200. Three lacked a recorded positive output count. One also lacked a first delta. No call was rejected. The following table counts attempts containing the full expected answer anywhere, single-line answers, answers beginning with the ticket and function in the right format, and answers ending with the expected slash and operator. All 19 messages containing the expected substring also ended with the requested slash and operator. For an answer ending in a strict comparison operator, a substring alone could also match an inclusive comparison. These diagnostics overlap and do not alter the grade.

| Job, phase and arm | Contains answer | One line | Correct prefix | Operator suffix | Calls | Failed | Rejected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold Plain | 0 | 2 | 0 | 0 | 58 | 1 | 0 |
| 1 cold Examples | 3 | 2 | 0 | 4 | 30 | 1 | 0 |
| 1 warm Plain | 0 | 5 | 0 | 0 | 30 | 0 | 0 |
| 1 warm Examples | 5 | 0 | 0 | 5 | 63 | 1 | 0 |
| 2 cold Plain | 0 | 2 | 0 | 0 | 29 | 0 | 0 |
| 2 cold Examples | 5 | 1 | 1 | 5 | 33 | 0 | 0 |
| 2 warm Plain | 0 | 2 | 0 | 0 | 29 | 0 | 0 |
| 2 warm Examples | 6 | 0 | 0 | 6 | 32 | 0 | 0 |

The initial request matched for all 32 pairs before adding the paragraph and differed for all pairs afterward. No pair with complete hit counts had identical prompt cache hit sequences. All eight within-phase changes were zero in each comparison. The invalid event stream precluded a paired interval for job 1 cold. The three remaining intervals were [0, 0] from 4,000 resamples of whole rounds. This is a small study of prompt behavior. It cannot estimate performance gains, GPU usage or tuning payback.

| Job, phase and arm | Task p50 s | Task p95 s | Queue p95 ms | First delta p95 s | Median tokens/s | Max RSS GiB | Max p99 wake ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold Plain | 53.38 | 259.89 | 1.734 | 12.872 | 3.13 | 4.918 | 3.35 |
| 1 cold Examples | 52.93 | 110.03 | 1.350 | 13.430 | 2.87 | 4.189 | 2.59 |
| 1 warm Plain | 22.30 | 78.04 | 1.063 | 2.809 | 4.80 | 4.959 | 4.64 |
| 1 warm Examples | 32.35 | 242.83 | 1.885 | 2.880 | 5.61 | 4.817 | 2.92 |
| 2 cold Plain | 137.07 | 190.31 | 1.396 | 63.295 | 1.19 | 4.180 | 3.58 |
| 2 cold Examples | 143.42 | 217.44 | 1.336 | 66.176 | 1.19 | 4.402 | 3.88 |
| 2 warm Plain | 62.55 | 68.41 | 1.435 | 11.256 | 2.49 | 4.598 | 4.78 |
| 2 warm Examples | 65.63 | 71.05 | 1.348 | 11.296 | 2.56 | 4.708 | 5.23 |

Timing and RAM definitions match the original comparison. The [hosted regrade](https://github.com/nazeeh111/Reflow/actions/runs/49219740918/job/151418399898) checked both original artifact hashes before evaluating the 64 new attempts. Its aggregates match the published logs. Offline verification uses those logs directly and requires no access to expiring artifacts.

## Offline regrading

Run the following from the full checkout. The newer scorer withholds intervals on the two zero-call jobs. Regrading needs no weights or account.

```sh
python3 -m research.code_tasks --output evidence/serving/code-startup-1.jsonl
python3 -m research.code_tasks --output evidence/serving/code-startup-2.jsonl
python3 -m research.code_tasks --output evidence/serving/code-1.jsonl
python3 -m research.code_tasks --output evidence/serving/code-2.jsonl
python3 -m research.format_review evidence/serving/format-1.jsonl evidence/serving/format-2.jsonl
python3 -m unittest tests.test_code_tasks tests.test_format_review
```

## Can Codex use tools and request a JSON schema at once?

On this Magnitude worker both attempts with the CLI's schema option returned HTTP 400. The [pinned native bridge](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/templates/native/src/abi.cpp#L318-L325) explicitly rejects this combination. The pilot observed the status and the outgoing format hash. It stored no server error text. For this worker, keep the tool turn and schema-only turn separate, as in the [two-turn API check](tool-return.md). The normal Reflow Codex command does not pass a schema.

[Failed development job](https://github.com/nazeeh111/Reflow/actions/runs/49243141880/job/151494342217) · [Design](../research/CODE.md#can-the-cli-request-a-structured-final-answer-and-still-use-tools) · [Ledger](../evidence/agent/codex-structured-pilot.jsonl) · [Summary](../evidence/agent/codex-structured-pilot-summary.json)

One known development fixture ran under Codex 0.177.1 with Qwen3.5 4B Q4_K_M on a four-vCPU Xeon 6975P-C, with only loopback available. Both prompts requested the same three JSON fields. Only the second condition supplied a schema file. The common kernel snapshot took 178.64 seconds to prepare. All four attempts met the memory and wake limits. Each failed. The initial requests matched with the text controls removed. This is a feasibility check in fixed order.

| Condition | First attempt | HTTP 200 / offered | Completed Responses | Task s | p95 queue ms | Peak RSS GiB | p99 wake ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Prompt, cold | Timeout | 40/40 | 39 | 255.33 | 1.862 | 4.846 | 2.402 |
| Prompt, warm | Timeout | 42/42 | 41 | 242.59 | 1.915 | 5.036 | 2.470 |
| Schema, cold | Rejected | 0/1 | 0 | 11.46 | 0.787 | 3.318 | 0.886 |
| Schema, warm | Rejected | 0/1 | 0 | 2.43 | 0.806 | 3.369 | 0.526 |

The 240-second CLI timeout ended the prompt-only attempts. The cold clock also includes worker launch. Each timeout left a final call without a completion count. The harness discarded partial transcripts on timeout, so it could verify no command evidence in those two attempts. This cannot determine whether the CLI ran any commands before termination. The schema attempts produced invalid or failed CLI events. No reply earned credit. A successful HTTP status alone does not establish a completed response or successful task.

```sh
python3 -m research.structured_agent evidence/agent/codex-structured-pilot.jsonl
```

The [first launch of the separate-turn diagnostic](https://github.com/nazeeh111/Reflow/actions/runs/49246923735/job/151507074871) stopped in the suite before the experiment. One of 260 tests failed. The new structured pilot filename placed it in the collection of older application checks. Its protocol requires a different grader. The file and summary now use the existing `codex-` prefix for separate studies. Their SHA-256 values are unchanged. The failed setup yielded no model calls and zero successful tasks from its planned cold and warm offers. The next diagnostic retains the same fixture.

## One separate formatting request

Codex read the source and ran the reproducer on the known fixture in both phases. Neither direct answer matched the required text. Each additional tool-free Responses call, given only the quoted diagnosis, fixed instructions and the schema, returned all three exact values. No model answer was executed or used to change a test. These are **two observations on one development fixture**. The [two new jobs](extraction.md) tested this strategy on fresh modules and retained all failures. They show that the two steps can run together on this system.

[Successful offline job](https://github.com/nazeeh111/Reflow/actions/runs/49248105370/job/151511047856) · [Protocol](../research/CODE.md#separate-final-turn-on-the-same-development-fixture) · [Ledger](../evidence/agent/codex-separate-turn.jsonl) · [Summary](../evidence/agent/codex-separate-turn-summary.json)

| Phase | HTTP 200 / offered | Direct exact | Complete after formatting | Formatting call s | Full task s | Peak RSS GiB | p99 wake ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 4/4 | 0/1 | 1/1 | 5.82 | 54.93 | 4.05 | 1.83 |
| Warm | 4/4 | 0/1 | 1/1 | 3.93 | 18.71 | 4.48 | 2.21 |

The four-vCPU AMD EPYC 9V45 host took 70.18 seconds for shared kernel preparation before measuring. Cold time includes worker launch, which reported ready after 9.02 seconds. Both measurements include the CLI and its three calls, the fourth call and gateway queuing. The full attempts finished within the 90 and 60 second budgets. The earlier failed pilot ran on a different host with a different question. No timing comparison, serving gain or general recommendation follows from these observations.

```sh
python3 -m research.final_turn evidence/agent/codex-separate-turn.jsonl
```

See the [retained setup failure](../evidence/qualification/codex-pilot-setup.json) and the [command evidence limit](review.md#disconnected-diagnosis-and-local-planning). The historical task logs store flags derived from command text and observed output. New runs check the executable and complete argument group before accepting a reproducer. This change cannot be applied retroactively to unretained transcripts.
