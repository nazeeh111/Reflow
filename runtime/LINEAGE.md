# Source selection and request path

Reflow is one local application. Its runtime experiment extends the [standalone Magnitude engine](https://github.com/magnitudedev/magnitude/tree/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine). There is one set of upstream model semantics, generation, memory and scheduling rules. A small patch is applied to a digest-checked source tree. Unmodified and patched builds share the same lock and compiler. The client is separate from the measurement instrument.

## Earlier work

The source search covered existing Reflow, Magnitude and AHEADDB Flux names, ownership and file history. No earlier matching inference implementation surfaced in the inspected project sources. [AHEADDB at ab02261](https://github.com/nazeeh111/AHEADDB/tree/ab02261b4a07583a5f37e818dab03af95ddf7e41) is a separate PostgreSQL prediction platform. The eight branch heads and 24 reachable commits inspected gave no reason to treat its tables, API or history as part of the inference runtime. This project does not import, rename or migrate AHEADDB.

After [AHEADDB advanced to 43958a0](https://github.com/nazeeh111/AHEADDB/tree/43958a0fc9f2b870e81762c905e1054494cf0ffb), a second read-only check covered nine branch heads, 28 reachable commits and 339 distinct file versions. No branch name, commit subject, file name or file content matched Reflow, Magnitude or Flux. This check covers the available Git history only.

## From arrival to output

1. The gateway authenticates a request, excludes nonlocal model and media options, bounds queued work and keeps the client's original timeout. Queue wait appears in the response. A socket close cancels the pending or active upstream connection.
2. [The CLI](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/cli/src/main.rs) resolves the single local package and planner settings. It starts the worker and mounts [the shared router](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/lib.rs). The Chat Completions, Responses and Messages handlers adapt inputs and bind the same loaded model.
3. [The scheduler owner](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/scheduler/src/owner.rs) owns live work. It prepares prefill and decode rounds under the [existing policy](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/scheduler/src/policy.rs). [Prefix reuse](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/scheduler/src/prefix_cache.rs) depends on matching the actual path to a valid state boundary. Rows can be shared between retained and submitted work.
4. The [execution and memory contract](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/docs/engine/scheduling.md) already accounts for in-flight launches and storage rights. A logical eviction alone cannot pay for a new allocation. Reflow leaves this ownership and numerical work with the engine.
5. Generation events return through the protocol handler. Chat traces request native progress and usage. The client distinguishes the first visible content, terminal output and stream completion. A socket interruption can leave committed work on the device until completion. The integrity checks compare the next result to a fresh process.

## Experiment scope

[The ladder implementation](https://github.com/GuyOnWifi/vllm-ladder/tree/94621b348442bbf46ed738a544de6bb1a280d1e2) and [its write-up](https://easonhuang.dev/blog/llm_inference_engine) motivated separating batching, caching and launch costs. The [elastic KV study](https://arxiv.org/abs/2608.23658) motivated the smaller-prefill control. Their hardware, measurements and model formats are not Reflow results.

The development machine exposed an x86-only llama.cpp library on Apple Silicon. An early decode-heavy trace showed substantial wall time in decode and a highly loaded host. The optional CPU limit tests whether fewer workers can reduce contention. That observation alone cannot justify a new numerical kernel, a different allocator, a permanent policy change or a GPU claim. The [locked sources](lock.json) and [experiment protocol](../research/SERVING.md) define the reproducible comparison.
