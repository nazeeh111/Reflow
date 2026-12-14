# CPU control experiment

This experiment asks whether admitted batching, exact prefix reuse or smaller prefill chunks improve correct, on-time next-token work on a constrained CPU. It uses the fallback library directly. It cannot estimate a Magnitude speedup or GPU performance. It does not measure a coding agent. The production service remains conservative.

## Frozen controls

The development trace uses seed 10. Before drawing any held-out values, the harness writes the configuration and its digest, including source, binary, loaded library identities on macOS, budgets, order and arguments. Real weights must match the SHA-256 in replay_cpu.py. Use the exact Qwen3 0.6B Q4_K_M blob from the Ollama qwen3:0.6b distribution. The instrument and planned thread policy use the same upstream llama.cpp source revision and pinned API. The dynamic library hashes, not the source label alone, identify what ran.

The execution host has 10 cores and an unusually high scheduler load. Use one worker at a time. Four prefill threads and one decode thread came from exploratory single-request runs. Keep that setting fixed in the policy comparison. Both worker slots always reserve 512 tokens. Process-cold starts include launch and readiness. The warm phase starts immediately in the same worker. Each arm receives the same cold history, and the policy decides which KV to retain. Filesystem pages may already reside in memory. This is a process-cold test only.

The serial arm admits one sequence at once. Batched admits two. Prefix adds same-slot exact prefix reuse and replays at least the final prompt token. Chunked also caps prefill at four tokens per sequence. These intentionally small chunks are a stress test. The first two tasks arrive together. The third task shares a prefix with the first. Its admission still requires an available slot before its deadline. Report whether actual prefix reuse occurred. Subsequent arrivals, prompts, budgets, per-task caps and expected exact completions are in the ledger. The five tasks span arithmetic, JSON continuation, a related request, a sequence and a code expression. They are synthetic microtasks. Each round uses new input values drawn after freezing. The generator can repeat a task. Hold the values fixed across the arms.

Run three integrity controls before timing. Check a cancellation after at least one generated token has entered KV with a second live sequence, an interrupted prefill, subsequent completions and an exact prefix hit. New processes supply two or more reference tokens. Require finite logits, identical greedy token IDs, bytes and fingerprints of all logits. A 64-bit fingerprint is a diagnostic, not a proof of equality. Stop before timing if any control fails.

## Analysis

Five complete paired rounds alternate forward and reverse order. Score every scheduled arrival, including rejections and queue time. Keep raw failures. Charge process launch to cold deadlines. A late completed task contributes throughput and zero deadline credit. An unknown or excessive process-lifetime worker peak RSS (2 GiB limit), worker failure, or missing or excessive host wake delay (p99 over 150 ms) disqualifies a phase. A warm phase retains the cold high-water mark. Delay is the overshoot of a 50 ms Python thread timer, including GIL delay. It does not establish GUI responsiveness. Wall time includes all probe IPC and logit fingerprinting. Per-launch process time ends after synchronization and excludes the fingerprint. Their difference includes startup, tokenization, IPC, sampling and host contention.

Compare each arm with serial, separately by phase. Report all paired count differences and a percentile bootstrap over pairs with a fixed resampling seed. Five pairs give very weak uncertainty information. Reject promotion on any observed output change, missing controls, incomplete pairs, resource violations or skipped reuse in a reuse arm. A favorable descriptive interval is insufficient for a public speed claim. Report calibration wall time separately. Without a repeatable quality-preserving improvement, tuning payback remains unknown. No recommendation score or accelerator estimate enters this comparison.

## What the offline check verifies

The [analyzer](analyze.py) reads the original version 2 controls.
It checks the registered model and source identifiers, arm order, seed
sequence, control outcomes and the recorded per-slot history across each
cold/warm pair. Rejected arrivals leave the last completed slot unchanged.
Elapsed time for a completion must agree with the first token and all
subsequent intervals to within one floating-point spacing per token.

The check recomputes correctness, late tasks, failures, rejections,
deadline credit, per-second rates and latency distributions from
individual arrivals. It also checks the surviving cold record from
an interrupted pair before including it in first-offer counts.
A changed rate or contradictory control invalidates the analysis even
when the file's own counts or prefix hash have been updated.

The ledger retains timer quantiles and a sample count. Replay checks
their order, repeated ranks and eligibility against the recorded limits.
Raw timer observations and independent measurements of worker RSS are
unavailable from these summaries. A consistent ledger cannot establish
that a particular binary actually ran or that any other workload is faster.
The [offline memory planner](../docs/PLANNING.md) has a separate purpose.

## Preserving interruptions

The [measured ledger](../evidence/mac/replay.jsonl) contains two interruptions. Every complete pair is retained. If a session stopped after its cold result, that cold record is kept in the interruption entry. Both phases are repeated with a new worker. No warm result from a restarted process can be paired to a prior cold observation. The analyzer reconstructs the exact bytes of both partial ledgers and checks their original hashes. Unknown outcomes remain visible with null latency and zero credit. Timing comparisons use complete pairs, with the additional arrivals shown separately. Interruptions disqualify promotion.

Run the following from the repository root. The test also checks that altering a partial ledger, orphaned record or interrupted task count invalidates the result.

```sh
python3 -m research.analyze evidence/mac/replay.jsonl
python3 -m unittest tests.test_ledger tests.test_cpu_contract
```
