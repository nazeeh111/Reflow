# Evidence review

**Decision to withhold a performance claim.** The measured CPU comparison lost an exact answer. There is no measured consumer NVIDIA comparison. A reviewer independent of implementation regraded the available ledgers, including failures. This was fresh-context AI review with pinned inputs. No external human review or independent hardware replication is claimed.

## What was checked

| Review | What changed |
| --- | --- |
| CPU harness before new input values were drawn | Added a shared-prefix predecessor check, interruption after committed decode, a second live sequence, fresh-process logits and intermediate failure accounting. |
| Storage, gateway and client | Validated GGUF tensor ranges, process-lifetime installer locks, calibration identity and the distinction between schema field names and media inputs. |
| Serving protocol before the draw | Bound memory sampling to process survival and both phase boundaries. Kept fixed and selected comparisons separate. Required real local inference for the agent result. Excluded repeated held-out request bodies and exercised direct interrupts. |
| Measured results | Regraded 432 serving rows, including 240 held-out arrivals. Reconstructed Mac denominators, both partial ledger hashes, tails and paired intervals. Reviewed input counts, cache hits and integrity evidence. |

## Disposition of measured findings

The reviewer found the same lost task and reproduced the negative interval in the [CPU serving results](evidence.md). The treatment of cache hits was too implicit. The report now gives actual hit differences and labels unobserved scheduler-only queue time and missing call IDs. Later runs record tool IDs. Changing the answer from a decimal string to an integer would change the original grading contract. The failure remains.

The original Mac summary mixed first offers and repeated phases. The corrected summary keeps both. Serial warm first offers earned 3 credits and completed pairs earned 4. Every comparison where both arms completed agreed on token IDs, text and fingerprints. Different admission patterns explain the other missing matches. The [analysis](../research/analyze.py) validates the two interrupted prefixes.

The reviewer proposed negative tests for incomplete controls, missing host samples, impossible cached token counts, worker failure and terminal verification. [The audit tests](../tests/test_audit.py) now exercise all five. Source verification uses the exact historical Git blobs and requires a full clone. The test suite also works in a shallow checkout.

```sh
python3 -m research.audit evidence/serving/paired.jsonl --git --summary evidence/serving/summary.json
python3 -m research.analyze evidence/mac/replay.jsonl
python3 -m unittest tests.test_audit tests.test_ledger
```

The measured review covered the first five-round Linux comparison, its two development traces and the five-round Mac control. It cannot qualify later builds, GPU behavior, arbitrary workloads or the safety of every model.

## Follow-up review

A new reviewer worked from an independent snapshot of the follow-up report, criteria, scoring programs and raw data. The review confirmed the scores and intervals in eleven serving logs. It checked all 32 paired Codex attempts, their file and answer hashes, deadlines, read evidence and first-request hashes. It verified the eleven wrong arithmetic answers. The apparent latency difference on the first call warranted a separate control for the stock trace exporter. No overall serving or agent reliability advantage met the criteria.

The reviewer also reproduced a reporting failure when an entire phase timed out. The admission recorder now accepts an empty queue sample and retains all rejected or timed-out arrivals. A [regression test](../tests/test_product.py) replaces consecutive phases with eight timeouts and eight rejections and verifies that later trials remain counted. All historical phases contained at least one completion. Their grades stand.

The historical cancellation count was higher than the number of transport timeouts. A socket test reproduced a false cancellation on each protocol when a client closed after the final event and the worker socket stayed open. [The gateway](../reflow/server.py) now distinguishes completed streams from live requests. The test also checks that an early disconnect still releases the worker and preserves the next answer. Historical counters remain unchanged.

The review called for one frozen source revision across three Codex checks, and separate treatment of missing comparison fields. The [new reliability sample](validation.md#protocol-and-repeatability-checks) keeps the first failed task. [The analyzer](../research/codex_pairs.py) now reports the number of observable pairs and returns null for unrecorded fields. The original paired study never recorded a pre-instruction hash. Its reported initial wire hashes are available.

This review covered the first Codex pairs, the startup experiments, the fixed direct controls, product and queue checks and the one-versus-two active comparison. It preceded the new reliability sample, instruction intervention, four-way admission test and standalone exporter study.
