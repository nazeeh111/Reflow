# When one extra call is not enough evidence

The 90-character Separate instruction gave **348 correct responses in 348 attempts** on two Linux CPU jobs. It was shorter than the 149-character pilot alternative and longer than the 73-character Repeat control. On the primary comparison with Repeat, each job improved by one question on three APIs. Both intervals include zero. The [prespecified decision](https://github.com/nazeeh111/Reflow/blob/f0b627eb0f7cce9455025f34d287f039bc28fa5e/research/HOST_CALLS.md#test-new-inputs-before-changing-the-application) did **not** qualify an installer change.

[Job A](https://github.com/nazeeh111/Reflow/actions/runs/49295497856/job/151673688234) · [Job B](https://github.com/nazeeh111/Reflow/actions/runs/49295505929/job/151673717850) · [Job receipts](../evidence/qualification/hint-check.json) · [Common archive verification](../evidence/qualification/linux-records.json)

On each host, one unprivileged, disconnected Qwen3.5 0.8B Q4_K_M worker served all 522 requests. Its automatic extra instruction was off. The collector sent the original request, the repeated-call hint and the [separate-call instruction](../research/HOST_CALLS.md#separate-development-pilot-on-the-observed-failures) in a balanced order. Only the API, question and planned instruction changed between triplets. Cache partitions were unique for primary requests and absent on the transfer tasks. Changing the system prompt tests model behavior. It cannot measure serving speed.

## Ordered-call results

Each host received 52 new questions outside the 713 exclusions. The 72 primary two-call offers per condition represent 24 questions presented on all three APIs. A separate 72 offers check single and triple calls. The transfer test has four natural-language tasks on each API. Three previous failures repeat before and after the main test. They have no weight in the primary estimate.

| Data and condition | Two calls / 72 | Singles and triples / 72 | Transfer / 12 | Earlier failures / 18 | All / 174 | p95 seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [A](../evidence/serving/hint-check-a.jsonl) · Original | 27 | 72 | 12 | 6 | 117 | 8.57 |
| A · Repeat | 69 | 72 | 12 | 18 | 171 | 8.77 |
| A · Separate | 72 | 72 | 12 | 18 | 174 | 8.76 |
| [B](../evidence/serving/hint-check-b.jsonl) · Original | 51 | 72 | 9 | 0 | 132 | 2.82 |
| B · Repeat | 69 | 72 | 12 | 12 | 165 | 2.90 |
| B · Separate | 72 | 72 | 12 | 18 | 174 | 2.90 |

The 97.5% intervals for extra timely two-call answers per round of six were [2.25, 5] versus the original on EPYC 7763 and [0.75, 2.75] on EPYC 9V45. The same comparisons against Repeat were [0, 1] on each host. The 95% sampled intervals against Repeat were [0, 0.75] on both. Each interval uses twelve whole paired rounds. Separate lost no correct or timely answers. Repeat missed one primary `fetch_entry` pair on A, one primary `read_item` pair on B, and both repetitions of the earlier `read_item` failure on B. The same missed pair appears on three APIs.

The new one-digit pairs used `load_item`. They did not test new one-digit `read_item` pairs. The [earlier six panels](host-calls.md) had already consumed all 72 ordered pairs of distinct digits from 1 to 9 under that name. Only the repeated 2 then 5 check covered that family here. The data cannot establish how the change would handle a fresh request in that family.

All 1,044 offers completed within 60 seconds. There were no rejections, invalid call IDs or ineligible windows. Each job's six interruption checks matched its fresh continuation. Peak sampled tree RSS was 1,541 and 1,525 MiB. The largest p99 timer delays were 8.01 and 2.66 ms. Readiness took 85.14 and 61.61 seconds. The entire jobs including measurement and controls took 3,431.70 and 1,140.21 seconds from worker launch, excluding online preparation. The [first summary](../evidence/serving/hint-check-a-summary.json) and [second summary](../evidence/serving/hint-check-b-summary.json) include dispatch delay, gateway queue time and the individual paired changes. The results do not estimate GPU behavior, tuning payback or general agent accuracy.

```sh
python3 -m research.hint_check --manifest evidence/qualification/hint-check.json evidence/serving/hint-check-a.jsonl evidence/serving/hint-check-b.jsonl
```
