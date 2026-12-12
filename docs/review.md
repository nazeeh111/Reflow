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
