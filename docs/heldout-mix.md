# One clean checkout under heavy Mac load

**Four correct answers, three wrong completions, three rejections and zero deadline credits.** All ten offers were late. The host timer and RSS limits passed in both phases. They did not guarantee a usable response time.

[Source at 9588465](https://github.com/nazeeh111/Reflow/commit/9588465c7f960b02a083ba461734283eeb6c171e) · [Local plan](../evidence/mac/heldout/plan.md) · [Draw](../evidence/mac/heldout/selection.jsonl) · [Raw records](../evidence/mac/heldout/mixed.jsonl) · [Independent recount checks](../tests/test_heldout_mix.py)

The fresh clone ran the fallback library probe on an Apple M4 with 32 GiB RAM and 10 CPU cores. The x86-64 build ran under Rosetta with SSE4.2, one decode thread and four prompt threads. It used Qwen3 0.6B Q4_K_M, greedy decoding, two 512-token slots and prefix reuse. The [native Apple study](native-arm.md) uses a different executable. This is a direct library check. It has no HTTP client, agent or GPU.

The draw records the local plan digest, source and worker identities and 38 excluded task combinations. The first proposed seed gave a new combination. All five prompts had appeared individually in [an earlier Rosetta panel](../evidence/mac/replication/panel-2.jsonl). Using zero-based indices, round 1 had both sums and round 4 had the JSON, sequence and code tasks. Only the combination was new. There is no external timestamp for the local draw. The same five tasks arrived at 0, 0, 120, 240 and 480 ms in each phase with deadlines of 60, 90, 120, 150 and 180 seconds. Cold includes process launch. Warm follows in the same process. Filesystem caches and competing host work were uncontrolled.

## Queueing and execution

| Phase | Completed / offered | Rejected | Correct | On time | Queue p95 | First token p95 | Finish p95 / p99 | Completions / s | Output tokens / s | Peak worker MiB | Wake p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 4 / 5 | 1 | 2 | 0 | 172.44 s | 221.51 s | 221.51 s | 0.0180 | 0.0225 | 572.31 | 17.20 ms |
| Warm | 3 / 5 | 2 | 2 | 0 | 205.01 s | 205.10 s | 205.22 s | 0.0146 | 0.0195 | 572.31 | 18.85 ms |

Times start at scheduled arrival. P95 and p99 are the maxima at these sample sizes. Queue and finish include requests rejected after exhausting their deadline before admission. First token uses only completed requests. Both sums were correct in each phase. The JSON continuation was wrong twice. The sequence expired in both phases. Code was wrong cold and expired warm. The second sum reused three prefix tokens in both phases. All seven completed responses matched the corresponding earlier split-thread prefix runs in the same phase on output text, token IDs and logit fingerprints. This includes the three wrong answers. There is no output comparison for a rejected request.

The worker spent 209.06 of 221.99 cold seconds and 204.58 of 205.26 warm seconds inside synchronized model steps. Those are elapsed times including any descheduling. The first step alone took 100.05 s cold and 113.44 s warm, beyond the first two budgets. Removing queue wait alone would still leave those first two requests late. The one-minute load averages were 243 and 230 at phase end. The measurement cannot separate contention, translation and model execution. With only one draw and no comparison arm, there is no speed estimate, uncertainty interval for a gain or tuning payback.

## Cancellation and restart

Preparation took 472.18 s including integrity checks. The worker cleared all seven positions after a decode interruption and both positions after a partial prefill interruption. Neither subsequent start got a stale cache hit. Intentional prefix reuse found three positions. All 11 prediction records matched fresh processes, including the three on the other sequence. Only the last of those three came after interruption. The fingerprints summarize full logit vectors. This is evidence for one build and configuration. It does not establish physical memory recovery or remove the [native numerical caveat](native-arm.md).

To regrade without downloading anything, run these commands from the repository root.

```sh
python3 -m research.analyze evidence/mac/heldout/mixed.jsonl
python3 -m unittest tests.test_heldout_mix
```

The analyzer reports `held_out=false` because the harness received an explicit seed from the separate draw. It compares the sole policy to itself. Its zero differences have no comparative meaning. The test checks the exclusion set against the earlier records.

For a new run use the [CPU replay recipe](REPLAY.md#numerical-cpu-probe) with seed `5827154124188588818` and a fresh output path. Retain the original records even when the machine is less busy.
