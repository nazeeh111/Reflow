# Do both lookup results survive the next turn?

**Yes, in all 36 exchanges in this test.** Each response contained both expected codes in the requested JSON fields. This took 72 real streaming requests to the local server. None were rejected, truncated or late. The client returned synthetic values under the model's call IDs without executing a tool.

[Protocol](../research/TOOL_RETURN.md) · [Implementation](../research/tool_return.py) · [Run](https://github.com/nazeeh111/Reflow/actions/runs/49229025277/job/151448308037) · [Raw data](../evidence/serving/tool-return.jsonl) · [Recount](../evidence/serving/tool-return-summary.json)

The [tested revision](https://github.com/nazeeh111/Reflow/commit/56a6f3d37b17ce49f02bec69238aac9c63afaa99) used one four-vCPU Linux runner on a Xeon 6975P-C. The unprivileged test and both workers had only loopback networking. The application served Qwen3.5 0.8B Q4_K_M, first through its Magnitude worker and then through Portable CPU. Both used the same SHA-256, a 4,096-token context, one slot, a 256-token prefill, greedy decoding and a 128-token cap per turn. The [native build](https://github.com/nazeeh111/Reflow/actions/runs/49218896542/job/151415677145) had also passed 122 scheduler and 109 serving tests, plus the tool-selection checks on three routes.

Each round used one new pair of distinct three-digit codes. All six combinations of worker and API saw that pair. On the first round the client sent 673 for lookup(4) and 290 for lookup(7). Every second response decoded to `{"first":673,"second":290}`. The first request and the final JSON schema contained neither code.

| Route | Ordered first calls | Valid final structure | Correct values by deadline |
| --- | ---: | ---: | ---: |
| Chat Completions | 12/12 | 12/12 | 12/12 |
| Responses | 12/12 | 12/12 | 12/12 |
| Anthropic Messages | 12/12 | 12/12 | 12/12 |

The 60-second clock started at the first request, after readiness. It included both turns, gateway queues and parsing. Startup is separate and can dominate a short session. The Magnitude worker used a two-second kernel tuning budget. That budget does not cap startup. Each worker had a 10 GiB process-tree RSS limit, 250 ms maximum sampling gap and 50 ms p99 host timer limit during the offers.

| Sequence | Ready | p50 exchange | p95 exchange | p95 queue per call | Peak sampled RSS | Host p99 wake |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Magnitude | 171.83 s | 2.82 s | 4.08 s | 0.236 ms | 1.62 GB | 2.91 ms |
| Portable CPU | 1.75 s | 5.30 s | 5.44 s | 0.213 ms | 1.05 GB | 0.14 ms |

With 18 exchanges per worker, nearest-rank p95 is the maximum. Peak RSS uses decimal GB and can double-count shared pages. The largest sample gaps were 64.0 and 61.7 ms. No device memory was measured.

The public ledger retains call-ID hashes, binding and completion checks, timings and outcomes. It omits raw second-request bytes and terminal frames. A reviewer can check the recorded links and grades but cannot reparse those frames independently.

This single panel used six distinct pairs, one process per worker, fixed worker order and a familiar question. Rendered templates, cache history and startup differ. There is no randomized worker comparison, speed estimate for other hosts or independent replication here. Correct copying in order cannot prove the model relies on IDs. The follow-up included the call history and a JSON schema, with no new tools offered. Simultaneous tool selection and schema generation in the same turn remain outside this check.

Regrade the recorded trial without weights or a network connection.

```sh
python3 -m research.tool_return --output evidence/serving/tool-return.jsonl
```
