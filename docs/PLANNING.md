# How much context fits?

Use `plan` before choosing a download. A slot is one concurrent
conversation. Context includes both input and output tokens in that slot.
The planner never changes the request or starts a worker.

## Find one setting to change

Try the same CPU workload with 4 GiB of available RAM, four slots and
the default 1 GiB reserve. These examples assume an empty Reflow store
and enough disk space for the catalog file. All three work offline.

```sh
python3 -m reflow plan qwen3-06b --ram-mib 4096 --concurrency 4 --context 32768
python3 -m reflow plan qwen3-06b --ram-mib 4096 --concurrency 4 --context 4096
python3 -m reflow plan qwen3-06b --ram-mib 4096 --concurrency 4 --context 4097
```

| Context per slot | Fit | RAM margin in bytes | Slot limit at this context | Context limit at four slots |
| ---: | --- | ---: | ---: | ---: |
| 32,768 | over-budget | −13,122,248,704 | 0 | 4,096 |
| 4,096 | likely | 31,088,640 | 4 | 4,096 |
| 4,097 | over-budget | −86,351,872 | 3 | 4,096 |

At the first setting, reducing concurrency alone cannot fit even one
conversation. **Keep four slots and try 4,096 tokens each.** Another
token crosses a 256-token allocation boundary. An installed file can
have a smaller recorded byte count than the catalog ceiling, so check
again after installation.

The desktop suggests a smaller value from **Tokens per request** when it can keep all requested slots. If no listed context fits, it can suggest fewer slots. It never changes either input automatically. Freeing disk space is a separate step when the file itself cannot fit.

The [two 1,024-token startup failures](prefill.md#what-stopped-the-larger-launch) showed why a positive RAM margin alone is insufficient. The pinned Magnitude CPU worker admits explicit prefill steps through 512. Its [CUDA and Metal limit](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/src/planning.rs#L680-L692) is [4,096](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/batching/src/classes.rs#L4). These are maximum launch sizes. The GPU paths have no measured capacity result. A smaller prefill can process a longer context in multiple steps. The planner refuses unsupported launches even with `--allow-unknown`. It does not transfer the Magnitude bound to llama.cpp.

## Read the JSON

| Field | Meaning |
| --- | --- |
| `estimated_context_limit` | Largest likely-fit token count at the requested concurrency. Prefill, model, device and reserve stay fixed. |
| `estimated_slot_limit` | Largest likely-fit count up to 32 at the requested context. |
| `engine_prefill_limit` | The pinned Magnitude launch bound for this device. Null when this rule does not apply. |
| `ram_margin` | Available RAM minus `ram_needed` and the host reserve. A negative value is a shortfall. |
| `vram_margin` | Free CUDA memory minus `vram_needed` and the larger of 256 MiB and half the host reserve. Metal uses one shared RAM budget. |
| `disk_margin` | Free bytes minus additional bytes required when planning a catalog download. |

Each ceiling answers **one** question. Combining both maxima can
overcommit memory. A value of zero means no likely setting in the
allowed range. A null margin means the resource is unmeasured or
inapplicable. Unknown memory readings leave the ceilings null.
The observed [Mac uncertainty band](../evidence/mac/admission.json)
can also leave them null despite a positive margin. Disk space is
independent of both ceilings. Always inspect `fit` and `reasons`.

Use `compare` with the same flags and no model name to check the catalog.
All models share one RAM reading and, on CUDA, one VRAM reading.
An unavailable reading stays unknown throughout the comparison.
Only the requested workload can match an existing observation. Recheck
any revised workload separately. The command emits a report even when
the fit is unknown or over budget.

An absent CPU worker can still leave a pre-installation suggestion based
on a historical sample. If a detected worker differs from that sample or
its file cannot be read, `compare` withholds the suggestion. The memory
estimate, signed margins and ceilings remain available separately.

## Where the numbers come from

For the [Qwen3 0.6B architecture](https://huggingface.co/Qwen/Qwen3-0.6B/blob/main/config.json),
28 layers × 8 key/value heads × 128 values × 2 arrays × 2 bytes
gives 114,688 bytes per token. At 4,096 tokens and four conversations,
the dense cache costs 1,879,048,192 bytes. The catalog adds 640,000,000
bytes for weights and 671,088,640 bytes for working space at the
default prefill of 256. Subtract those costs and the 1 GiB reserve
from 4 GiB to recover the second row.

The [worker arguments](../reflow/engine.py) and [capacity model](../reflow/plan.py)
make different assumptions for each engine. Context cannot fall below
128 tokens or the fixed prefill, and cannot exceed the model limit.
The conservative dense estimate gives no credit for reuse, paging or
[alternative cache strategies](https://huggingface.co/docs/transformers/kv_cache).
These are memory estimates. They cannot predict throughput, time to
first token, correctness or successful startup.

For measured outcomes, see the [CPU control protocol](../research/PROTOCOL.md).
Replay validates the historical observations separately from the planner.
