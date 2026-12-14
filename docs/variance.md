# Is the arithmetic miss specific to Reflow?

**All 18 isolated trials answered 69 instead of 71.** During an eight-request burst the same prompt got three correct answers out of 18. The three workers were the pinned Magnitude default, the same binary with trace sampling off and the Reflow worker. The error occurred on all three. This does not identify the cause of each wrong answer or invalidate the original regression.

[Disconnected job](https://github.com/nazeeh111/Reflow/actions/runs/49266894092/job/151574864662) · [Raw diagnostic](../evidence/serving/variance.jsonl) · [Recomputed rows](../evidence/serving/variance-summary.json) · [Earlier failure](sampling.md) · [Checker](../research/variance.py)

The job reproduced the exact failed input from the earlier AMD panel, including the long build-report prefix and the question ending in 68 + 3. The worker reported 313 input tokens, three generated tokens and zero hits in every target response. Reuse was disabled. All six combinations of worker and isolation were tested three times with a cold and warm phase. This is a repeated diagnostic, with no held-out credit claim.

| Four-vCPU EPYC 7763 | Target alone | Target in burst | All burst responses correct | Total late |
| --- | ---: | ---: | ---: | ---: |
| Default | 0/6 | 0/6 | 42/48 | 54/54 |
| Sampling off | 0/6 | 1/6 | 43/48 | 54/54 |
| Reflow | 0/6 | 2/6 | 44/48 | 54/54 |

All 162 requests finished, 129 correctly and **zero on time**. There were no rejections or missing replies. All 36 phase monitors met the 6 GiB and 50 ms p99 wake limits. The maximum observed group RSS was 4,401,221,632 bytes and worst p99 wake delay was 4.092 ms. The shared kernel preparation took 91.347 s and the measured launches including shutdown totaled 2,112.534 s. No GPU memory was measured.

For the isolated input the midpoint median end-to-end time was 13.124 s. The corresponding medians of backend prompt and prediction times were 12.693 s and 0.412 s. These are separate medians. The prompt portion alone exceeded the 12-second task deadline. The next [fixed comparison](../research/PREFILL.md) tests a smaller and larger prefill step.

## What changed on disk?

Before each launch, the private copy matched all 870 files and 270,199 bytes. Both stock controls retained the original manifest. Every Reflow launch added the same zero-byte record lock in the [canonical store's lock directory](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/seismic/io/src/store.rs#L248-L256). The path hash and empty content digest matched across all six launches. No existing data file was removed or changed. This explains the differing file count on this host. The earlier jobs did not save change lists. A lock entry says nothing about physical release or KV consistency.

```sh
python3 -m research.variance evidence/serving/variance.jsonl
```

The [results of that prefill comparison](prefill.md) cover both original workers and 1,152 new arrivals.
