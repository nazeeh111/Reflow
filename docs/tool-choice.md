# Which worker followed ordered tool requests?

This measures the earlier worker. Read the [follow-up instruction study](tool-instruction.md) for the 4,096-token, one-slot CPU setting in the release.

**Use Portable CPU for the tested two-call setup with the pinned 0.8B file.** When callers required a function and asked for two lookups in order, llama.cpp passed all 18 first requests in each job. The original Magnitude route stopped after one on all 18 in each. Repeating the requests gave the same totals. This result concerns one type of request with one tool. It says nothing about the quality of a full Codex session or a serving speedup.

[Protocol](../research/TOOL_ORDER.md) · [Frozen source](https://github.com/nazeeh111/Reflow/commit/da9b1552cfab4cc1eea6c0ec7bebb2224a6d51d5) · [First job](https://github.com/nazeeh111/Reflow/actions/runs/49022775150/job/150788103815) · [Second job](https://github.com/nazeeh111/Reflow/actions/runs/49022777767/job/150788109334)

## What ran

Both jobs used the same catalog Qwen3.5 0.8B Q4_K_M file, the same two CPU worker digests and the same gateway. Each had four Linux virtual CPUs with only loopback networking. A server started for each worker in each of six rounds. Both workers received the same 18 shuffled requests sequentially and then repeated them. The second pass reused the process. The first pass included other requests in that process. Startup was outside the 60-second per-request deadline. The 4,096-token context, one active slot, 256-token prefill, zero temperature, 128-token cap and request body for each pair were fixed. Templates, grammar, cache behavior and dispatch times may differ across workers.

Each worker faced 216 requests per host. The client required an intact stream with distinct call IDs, the right count, exact order, function names and integer arguments. The application never executed a lookup. No answer was altered or retried. The [review](review.md#tool-selection) explains limitations of the original stream decoder. Stored call records cannot rule out malformed raw frames. All 864 requests completed on time, with zero rejections and no violations of the 10 GiB sampled tree RSS, 250 ms RSS sample gap and 50 ms host p99 wake bounds. All 128 incorrect responses returned the correct first lookup and stopped. RAM and host measurements cover service passes. They exclude preparation and startup. There is no VRAM reading.

## What changed

Every cell is out of 18 per pass. First and second passes had identical totals in every cell. Each round uses one value set across Chat Completions, Responses and Anthropic Messages. Mandatory means required for Chat Completions and Responses and named for Messages. Automatic omits that field.

| Choice | Calls requested | Magnitude on EPYC 9V74 | Portable on EPYC 9V74 | Magnitude on EPYC 7763 | Portable on EPYC 7763 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mandatory | 1 | 18 | 18 | 18 | 18 |
| Mandatory | 2 | 0 | 18 | 0 | 18 |
| Mandatory | 3 | 6 | 18 | 5 | 18 |
| Automatic | 1 | 18 | 18 | 18 | 18 |
| Automatic | 2 | 18 | 18 | 15 | 18 |
| Automatic | 3 | 18 | 18 | 18 | 18 |

For the primary mandatory pair, the change per three-protocol round was +3 on every round and pass. The paired 95% bootstrap intervals were [3, 3] in both jobs and both passes. This reflects identical differences in six rounds per job. It is not a population reliability bound. No correct answer was lost. On mandatory triples, all correct Magnitude answers came from Messages. The changes per round were +2 [2, 2] on the first host and +2.17 [2, 2.5] on the second. For automatic doubles the changes were 0 [0, 0] and +0.5 [0, 1.5]. The remaining changes were zero. Each interval resamples whole rounds 4,000 times. Repeats stay separate.

The two jobs drew independently. Each contained 108 distinct request bodies. One two-call prompt, 80 then 64, occurred in both. This accounts for six shared bodies across both tool choices and all three protocols. There were 11 distinct two-call prompts. With the duplicate counted once, Portable CPU completed 33 of 33 mandatory first requests correctly, versus zero of 33 through Magnitude. The follow-up [instruction control](../research/SELECTION.md) excludes every prior 0.8B body.

## Costs and limits

| CPU and worker | Correct across passes | p95 queue at gateway | p95 elapsed | Peak tree RSS | Worst p99 wake | Longest startup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| EPYC 9V74, Magnitude | 156/216 | 0.260 ms | 3.534 s | 1.58 GB | 2.93 ms | 137.76 s |
| EPYC 9V74, Portable | 216/216 | 0.228 ms | 2.005 s | 1.02 GB | 1.53 ms | 2.03 s |
| EPYC 7763, Magnitude | 148/216 | 0.316 ms | 5.002 s | 1.59 GB | 4.54 ms | 147.05 s |
| EPYC 7763, Portable | 216/216 | 0.288 ms | 2.841 s | 1.02 GB | 1.42 ms | 2.51 s |

Queue time includes ingress but excludes unobserved waiting inside the engine. Tree RSS can double-count shared memory. Outputs varied in length and closed-loop arrivals followed earlier completions. This study cannot establish an isolated latency benefit. The separate [installer checks](validation.md#installed-applications) used the original short prompt on macOS, Windows and Linux.

[First records](../evidence/serving/tool-order-1.jsonl) · [First regrade](../evidence/serving/tool-order-1-summary.json) · [Second records](../evidence/serving/tool-order-2.jsonl) · [Second regrade](../evidence/serving/tool-order-2-summary.json)

To repeat the scoring without a model, run both commands from the checkout root.

```sh
python3 -m research.tool_order --output evidence/serving/tool-order-1.jsonl
python3 -m research.tool_order --output evidence/serving/tool-order-2.jsonl
```
