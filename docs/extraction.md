# Can a separate formatting request recover a correct diagnosis?

**Keep the default agent prompt and behavior.** Codex answered none of 32 direct tasks exactly. An additional local, tool-free request returned 23 of 32 correct answers within the original time and resource budgets. Eight formatted replies chose the wrong comparison operator. One source task timed out before formatting. Only one job passed the full reliability rule.

[Frozen experiment](https://github.com/nazeeh111/Reflow/tree/7290e0d2a264fdd74a29a44cdcdb15ce3c69f6c1) · [Decision rules](../research/CODE.md#compare-direct-and-separately-formatted-answers-on-unseen-modules) · [Job A](https://github.com/nazeeh111/Reflow/actions/runs/49251538899/job/151522587451) · [Job B](https://github.com/nazeeh111/Reflow/actions/runs/49251543913/job/151522603566)

## What ran offline?

Both Linux jobs reported four vCPUs on a Xeon 6975P-C. The network namespace contained only loopback. Each used Codex 0.177.1, read-only tools, the same Reflow worker executable and Qwen3.5 4B Q4_K_M weights. The engine used 32,768 context tokens, one slot and 256 prefill tokens. Greedy generation allowed 512 tokens per request. Each job drew eight new Python modules from a known task family. None repeated the [earlier 48 modules or the pilot](code-tasks.md). The exact ticket, failing function and comparison operator were withheld from the prompt. The generated reproducer distinguishes the faulty function, and the fixture generator independently verified the intended repair. No model answer was executed.

Both strategies used the same CLI question. Each attempt had to show successful commands reading the failing definition and running the reproducer, a completed turn and an unchanged workspace and session. Direct required the final CLI reply to match `ticket/function/operator` after removing surrounding whitespace. Split required a completed CLI turn and a separate request containing only the quoted reply, extraction instructions and a schema with the four possible operators. It required three exact string fields and the same literal target after joining them with slashes. No partial credit. The extra call has its own 512-token allowance and counts against the same task clock. The number of requests and total generated tokens can differ.

[Ledger A](../evidence/agent/codex-extract-a.jsonl) · [Ledger B](../evidence/agent/codex-extract-b.jsonl) · [Summary A](../evidence/agent/codex-extract-a-summary.json) · [Summary B](../evidence/agent/codex-extract-b-summary.json)

## What did the pairs show?

| Job and phase | Direct credit | Split credit | Paired 95% change | Lost correct | Same first request | Same CLI reply | Same CLI cache counts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A cold | 0/8 | 3/8 | [0.125, 0.75] | 0 | 8/8 | 3/8 | 0/7 |
| A warm | 0/8 | 4/8 | [0.125, 0.875] | 0 | 8/8 | 3/8 | 1/5 |
| B cold | 0/8 | 8/8 | [1, 1] | 0 | 8/8 | 1/8 | 1/8 |
| B warm | 0/8 | 8/8 | [1, 1] | 0 | 8/8 | 1/8 | 1/8 |

The intervals use 4,000 resamples of eight complete paired modules within each job and phase, including zero scores. Each describes the change in credited tasks per pair. A repeated value of one in job B means every sampled pair gained one. The intervals do not account for selection of this task family or differences between hosts. Both jobs and phases had positive lower bounds, but incomplete calls and errors in job A rule out the predeclared recommendation. Cold and warm observations share modules. The 64 attempts cover 16 unique inputs.

First request bytes matched after freezing the initial CLI metadata. No complete CLI request sequence was byte-identical across strategies. Cache comparisons count only pairs with full reported hit counts and omit the separate formatting request. Only eight of 32 pairs had the same final CLI reply hash. The additional call can also change warm cache contents. These observations compare entire agent strategies. They cannot isolate the value of formatting the same text, a runtime speedup or a tuning payback.

## Where did it fail?

| Eight attempts per row | Read | Reproduced | Valid format | Correct | Late | Eligible | Requests | Unfinished |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A cold Direct | 7 | 7 | 0 | 0 | 1 | 8 | 31 | 1 |
| A cold Split | 8 | 8 | 8 | 3 | 0 | 8 | 38 | 0 |
| A warm Direct | 6 | 6 | 0 | 0 | 2 | 8 | 104 | 2 |
| A warm Split | 7 | 7 | 7 | 4 | 1 | 8 | 76 | 1 |
| B cold Direct | 8 | 8 | 0 | 0 | 0 | 8 | 31 | 0 |
| B cold Split | 8 | 8 | 8 | 8 | 0 | 8 | 38 | 0 |
| B warm Direct | 8 | 8 | 0 | 0 | 0 | 8 | 29 | 0 |
| B warm Split | 8 | 8 | 8 | 8 | 0 | 8 | 38 | 0 |

Valid format counts only the separate three-field objects. No direct CLI reply was exact, including the CLI stage of Split. All 385 request headers had HTTP status 200 and no request was rejected. Four streams lacked completed output counts. In job A, two direct and one split warm invocation reached the 240-second CLI timeout. One direct cold invocation ended with invalid CLI event evidence. The missing transcripts establish no command success for those attempts. All four were late. All other 60 attempts had the required read and reproduction evidence. Job A correctly exited with failure.

Thirty-one separate formatting calls returned valid objects. All 31 had the right ticket and function. The eight wrong operators occurred on five job A modules, including three of the four attempts expecting `>`. The fourth timed out before formatting. The other job recovered every operator in both phases. This field breakdown is descriptive. The retained hashes cannot recover the source text or explain where an erroneous diagnosis originated.

## Time and memory

The common kernel preparation took 182.11 seconds on A and 178.84 on B. All 32 worker launches began with a verified copy of their own job's cache. Each copy retained its initial digest. Filesystem cache was uncontrolled. Median worker startup was 7.01 and 6.76 seconds, respectively. Cold time includes launch. Warm starts a fresh Codex profile on the same worker. Deadlines are 90 and 60 seconds, including gateway wait and all calls. The host limit was 50 ms p99 timer overshoot. The process tree limit was 10 GiB of sampled resident memory with gaps at most 250 ms. These CPU checks provide no VRAM measurements.

| Arm | Task p50 s | Task p95 s | Queue p95 ms | First delta p95 s | Median tokens/s | Credit/s | Peak RSS GiB | Worst wake p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A cold Direct | 46.51 | 102.96 | 0.905 | 12.28 | 2.90 | 0.000 | 4.312 | 2.71 |
| A cold Split | 48.63 | 68.20 | 0.989 | 12.51 | 3.01 | 0.007 | 4.203 | 3.51 |
| A warm Direct | 22.10 | 242.65 | 1.654 | 3.28 | 4.93 | 0.000 | 4.823 | 3.03 |
| A warm Split | 35.75 | 242.62 | 1.678 | 3.29 | 5.58 | 0.009 | 4.826 | 3.27 |
| B cold Direct | 49.92 | 66.80 | 0.863 | 11.86 | 3.45 | 0.000 | 4.166 | 2.60 |
| B cold Split | 54.01 | 56.94 | 0.858 | 11.81 | 3.71 | 0.019 | 4.202 | 2.90 |
| B warm Direct | 28.87 | 32.13 | 0.922 | 2.59 | 5.75 | 0.000 | 4.605 | 6.03 |
| B warm Split | 33.03 | 37.45 | 0.893 | 2.60 | 5.81 | 0.032 | 4.726 | 3.35 |

The task p95 is the largest of eight. Queue and first delta are per request. A delta may contain a tool argument. Three calls had no first delta. Median throughput uses total output tokens divided by full attempt time for the 60 attempts with positive output counts on every call. Credit rate divides all credits by summed time for all eight attempts, including failures. RSS may double-count shared memory or miss a short peak. No deployment setting or worker code was changed by this test.

Regrade both jobs offline from the checkout.

```sh
python3 -m research.diagnosis_pairs evidence/agent/codex-extract-a.jsonl evidence/agent/codex-extract-b.jsonl
```

The [independent review](review.md#disconnected-diagnosis-and-local-planning) reproduced the grades and found a limit in the original command evidence. The saved output and command flags cannot prove an exact shell argument list. Historical answers retain that qualification. Later runs check complete argument groups. An exploratory check found only two of the 23 gained credits among the eight pairs with identical original reply hashes.
