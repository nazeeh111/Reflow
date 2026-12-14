# Do batching and prefix reuse rescue more CPU deadlines?

**No policy finished more correct tasks by the deadline.** Every policy earned 96 of 160 credits. The four policies agreed on all 960 paired comparisons of output, token IDs and logit fingerprints. All 640 scheduled arrivals completed, including 256 wrong answers and five late replies. No request was rejected. The measurements support keeping the existing behavior.

The model completed all 128 sums, 128 related sums and 128 sequences correctly and on time. All 128 JSON completions produced the next number followed by a comma and opening quote instead of the closing brace. All 128 code expressions returned `1` for a longer string's length. The five late answers were already incorrect JSON replies from the small-chunk policy in panel 2. Neither batching nor prefix reuse repaired the repeated mistakes.

[Protocol](../research/REPLICATION.md) · [Frozen source](https://github.com/nazeeh111/Reflow/tree/f6adec0883683e99b84efe6af0c8a9d4a111bab1) · [Draw](../evidence/mac/replication/draw.jsonl) · [Panel 1](../evidence/mac/replication/panel-1.jsonl) · [Panel 2](../evidence/mac/replication/panel-2.jsonl) · [Recomputed report](../evidence/mac/replication/report.json)

This follow-up uses the llama.cpp CPU library directly on a 10-core Apple M4 with 32 GiB of unified memory. The available library ran under x86-64 Rosetta with SSE4.2. The weights were Qwen3 0.6B Q4_K_M, SHA-256 `7f4030143c1c477224c5434f8272c662a8b042079a0a584f0a27a1684fe2e1fa`. The raw headers identify the probe binary and loaded libraries. The installed 0.6B desktop control uses Q8_0. No Codex process, Magnitude worker, GPU or network service ran in this probe. The results cannot establish an effect on those paths.

## How the runs were paired

The [draw procedure](../research/cpu_replication.py) froze the implementation hashes, settings and two panels before launching either panel. It preserved all 13 candidate seeds rejected for repeats, development overlap or overlap with prior Mac controls. Sixteen new mixes survived. There are only 60 possible mixes. Individual prompts can recur. The inner replay labels its seeds specified because the outer procedure supplied them. Only the outer procedure checks the held-out draws. No result was used to discard a measured run.

The original single-panel protocol recorded loaded-library hashes before drawing values. In this two-panel follow-up the outer draw fixed the probe binary, implementation, weights and host description. The inner replay recorded the six library hashes at the start of each panel, **after both draws**. The six hashes matched across panels and the earlier candidate. That agreement is a readback check. The outer manifest did not bind those library bytes in advance.

Each round scheduled the same five arrivals on each policy. Sum and JSON arrived together, followed by a related sum at 120 ms, a sequence at 240 ms and a code expression at 480 ms. The budgets were 60, 90, 120, 150 and 180 seconds respectively. The JSON continuation allowed two tokens. The other prompts allowed one. We compared exact bytes after greedy decoding. Process launch and all time in the queue count toward the cold deadlines. The warm phase used the same process immediately after cold. The filesystem cache was uncontrolled.

Each worker had two 512-token slots, four prefill threads and one decode thread. Serial admitted one task at a time. Batched admitted two. Prefix also retained the exact common prefix and replayed at least the last prompt token. Chunked kept this reuse and capped prefill per sequence at four tokens. Policy order alternated by round. A phase required a successful worker, at most 2 GiB worker RSS and host p99 wake delay at most 150 ms. That limit belongs to this [pre-existing CPU control](../research/PROTOCOL.md). The separate hosted installer comparison uses 50 ms.


## Host conditions and interpretation

The two panels recorded 10,020.07 seconds of timed phases. Preparation, including the three interruption trials in each panel, took another 252.81 and 415.63 seconds respectively. One-minute host load ranged from 143.04 to 262.40 on panel 1 and 117.91 to 267.56 on panel 2. The lower-load conditions that prompted this follow-up did not persist. Local tests and other work were also running. This was one heavily loaded physical host, with no isolated CPU time or controlled background workload.

All 128 measured phases met both recorded resource limits. Both reuse policies exercised the intended prefix in all 64 of their phases. No correct or credited answer changed relative to serial. Counting all answers regardless of correctness, Chunked finished 155 of 160 by deadline. Each other policy finished 160 of 160 by deadline. With eight zero differences in every comparison, bootstrap limits collapse to zero. This does not establish equivalence on unseen task families. Tuning payback is unknown. The earlier [CPU evidence](evidence.md#mac-cpu-controls) remains separate.

## Responses and budgets

Each row covers 40 offers in eight rounds. Wrong counts completed replies with incorrect output. Late counts every arrival that exceeded its deadline, including rejections. The last two columns count rounds within the memory and wake limits and rounds where the related prompt actually reused at least three cached tokens from the sum prompt.

| Panel and phase | Policy | Correct | Credited | Wrong | Late | Rejected | Eligible | Reused |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold | Serial | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 1 cold | Batched | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 1 cold | Prefix | 24 | 24 | 16 | 0 | 0 | 8 | 8 |
| 1 cold | Chunked | 24 | 24 | 16 | 0 | 0 | 8 | 8 |
| 1 warm | Serial | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 1 warm | Batched | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 1 warm | Prefix | 24 | 24 | 16 | 0 | 0 | 8 | 8 |
| 1 warm | Chunked | 24 | 24 | 16 | 0 | 0 | 8 | 8 |
| 2 cold | Serial | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 2 cold | Batched | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 2 cold | Prefix | 24 | 24 | 16 | 0 | 0 | 8 | 8 |
| 2 cold | Chunked | 24 | 24 | 16 | 3 | 0 | 8 | 8 |
| 2 warm | Serial | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 2 warm | Batched | 24 | 24 | 16 | 0 | 0 | 8 | 0 |
| 2 warm | Prefix | 24 | 24 | 16 | 0 | 0 | 8 | 8 |
| 2 warm | Chunked | 24 | 24 | 16 | 2 | 0 | 8 | 8 |

## Five late answers with small prefill chunks

Each of the following JSON continuations had a 90-second deadline. The reply was identical and incorrect in both cases. The [second panel](../evidence/mac/replication/panel-2.jsonl) numbers rounds from zero. Times include the queue.

| Round | Phase | Serial s | Chunked s |
| ---: | --- | ---: | ---: |
| 0 | Cold | 37.18 | 94.67 |
| 0 | Warm | 34.05 | 104.02 |
| 2 | Warm | 37.16 | 91.08 |
| 3 | Cold | 55.63 | 104.17 |
| 7 | Cold | 41.00 | 103.82 |

## Differences from serial

Use the same five tasks per round on both sides. Each 95% interval resamples the eight paired round differences 4,000 times. The change is credited tasks per round, with a range of −5 to +5. Wins count strict improvements out of eight rounds. The last two columns count individual task gains and losses, matched by round and name. A zero-width interval describes this small set of paired values.

| Panel and phase | Policy | Mean change | 95% interval | Wins | Correct +/− | Credited +/− |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 1 cold | Batched | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 1 cold | Prefix | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 1 cold | Chunked | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 1 warm | Batched | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 1 warm | Prefix | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 1 warm | Chunked | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 2 cold | Batched | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 2 cold | Prefix | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 2 cold | Chunked | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 2 warm | Batched | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 2 warm | Prefix | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |
| 2 warm | Chunked | +0.000 | [+0.000, +0.000] | 0 | 0/0 | 0/0 |

## Tail time and resources

Times are nearest-rank p95 in seconds. Queue starts at the scheduled arrival and includes cold launch delay. First measures the first token. Gap covers inter-token intervals on multi-token responses only. End measures time to completion or failure. Rates divide completions and output tokens by total wall time across the eight phases. Memory is the largest process lifetime peak, so the warm reading includes the cold phase. Wake is the largest host p99 timer overshoot across the eight phases. It does not measure UI frame time.

| Panel and phase | Policy | Queue | First | End | Gap | Tasks/s | Tokens/s | Peak MiB | Wake ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 cold | Serial | 52.38 | 70.09 | 70.09 | 2.47 | 0.084 | 0.101 | 674.0 | 11.50 |
| 1 cold | Batched | 52.87 | 82.22 | 82.22 | 20.95 | 0.083 | 0.100 | 674.1 | 10.38 |
| 1 cold | Prefix | 55.21 | 80.86 | 80.86 | 19.73 | 0.081 | 0.097 | 673.1 | 10.96 |
| 1 cold | Chunked | 52.27 | 75.46 | 75.46 | 21.73 | 0.077 | 0.093 | 673.4 | 11.06 |
| 1 warm | Serial | 48.76 | 63.02 | 63.02 | 3.01 | 0.095 | 0.114 | 674.1 | 12.20 |
| 1 warm | Batched | 44.33 | 69.36 | 69.36 | 19.27 | 0.093 | 0.112 | 674.1 | 12.43 |
| 1 warm | Prefix | 44.89 | 67.31 | 67.31 | 20.54 | 0.083 | 0.100 | 673.1 | 10.87 |
| 1 warm | Chunked | 51.38 | 79.1 | 79.1 | 19.88 | 0.080 | 0.097 | 673.4 | 10.85 |
| 2 cold | Serial | 82.54 | 98.38 | 98.38 | 6.99 | 0.053 | 0.064 | 672.3 | 13.24 |
| 2 cold | Batched | 72.33 | 109.98 | 109.98 | 31.9 | 0.050 | 0.060 | 672.8 | 14.15 |
| 2 cold | Prefix | 73.82 | 105.07 | 105.07 | 28.56 | 0.054 | 0.065 | 673.5 | 12.75 |
| 2 cold | Chunked | 94.19 | 137.64 | 137.64 | 30.29 | 0.044 | 0.052 | 674.9 | 13.87 |
| 2 warm | Serial | 78.34 | 94.13 | 94.13 | 4.51 | 0.057 | 0.068 | 672.3 | 12.95 |
| 2 warm | Batched | 67.05 | 96.33 | 96.33 | 39.62 | 0.056 | 0.068 | 672.8 | 12.41 |
| 2 warm | Prefix | 61.69 | 98.75 | 98.75 | 31.92 | 0.056 | 0.067 | 673.7 | 12.82 |
| 2 warm | Chunked | 83.71 | 123.16 | 123.16 | 27.82 | 0.045 | 0.054 | 674.9 | 13.33 |

## Cancellation and verification

Three interruption trials preceded each panel. In every trial the prefill interruption cleared two occupied positions and the decode interruption cleared seven, including a generated token. Follow-ups reported zero stale hits, an intended three-token prefix was reused and the other live sequence continued. The [CPU probe](../research/cpu_probe.cpp) compared token IDs, decoded bytes and 64-bit fingerprints of finite logits with independent fresh contexts. Matching fingerprints provide a diagnostic with collision risk. Cleared positions do not establish physically returned RAM or VRAM.

Regrade from a checkout using Python 3.11 or later. This checks the recorded data without a network or model. See [replay instructions](REPLAY.md#numerical-cpu-probe) to run the underlying probe.

```sh
python3 -m research.cpu_replication evidence/mac/replication
python3 -m unittest tests.test_replication tests.test_ledger
```
