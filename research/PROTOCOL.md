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

The [analyzer](analyze.py) checks a version 2 ledger against the
[recorder](replay_cpu.py) and [probe](cpu_probe.cpp). Recomputing a
configuration digest cannot change the fixed greedy, Q4_K_M settings,
the recording scopes or the worker contract. The command timeout must
be positive and at most 900 seconds.

**Follow the clock.** Add each scheduled arrival offset to its queue
time and latency to recover admission and completion in phase time.
The worker must be ready and the slot free. A rejection consumes no
tokens and leaves the previous completion in place. The reader allows
0.00001 ms for clock subtraction and up to five parts per million for
rounding of printed process durations. First-token time plus the
subsequent intervals must agree with elapsed time within one
floating-point spacing per token. While a synchronous step is running,
the recorder cannot admit or reject another task. Its printed process
duration gives a lower bound on the occupied interval before the sample.

**Reconcile each launch.** A completed request consumes
`prompt − hit + output tokens − 1` inputs. The final sampled token
remains pending. Each live slot contributes up to one quantum per
launch, and samples returned together share a clock reading. The
[published candidate](../evidence/mac/candidate.jsonl) cold phase has
three launches with 17, 4 and 15 inputs. Its second launch combines
one JSON input with three uncached inputs from the related prompt.
Changing that prompt's hit count from three to two would require a
fifth input in that launch.

**Compare like observations.** Across the entire ledger, the same prompt
text has one token count. A positive hit must agree whenever the previous
prompt, committed generated IDs and new prompt agree. The final generated
ID stays out of that comparison. For an identical 11-token prompt, the
reader accepts a ten-token hit or a reset to zero.

The recorder decodes each token piece separately. The same ID sequence
must give the same text, including when it occurs in a different arm or
in a retained cold phase. Control bytes and known pieces constrain the
split of a two-token output. Different sampled IDs remain possible.
An output ending before its cap requires a possible end token. A control
or a later observation continuing past that ID can rule it out.

**Preserve partial evidence.** A worker failure can leave recorded
launches for unfinished requests. The recorder omits their prompts
and slots, so the reader checks bounds from the surviving completions,
context and output caps. Each extra slot visit must explain at least one
input and at most one quantum. An admitted unfinished request occupies
a slot through failure. Later scheduled requests can have zero elapsed
time. A forced warm failure keeps the prior peak because no new reading
was taken. A failed phase earns no credit.

The reader also checks cancellation after the prompt and one generated
input, the partial prefill boundary, typed token pieces and end flags,
and agreement wherever two controls share a fresh reference. It
recomputes correctness, late tasks, failures, rejections, deadline
credit, per-second rates and latency distributions from individual
arrivals. The same checks apply to a surviving cold phase before it
can contribute to first-offer counts.

The ledger retains timer quantiles and a sample count. Replay checks
their order, repeated ranks and eligibility against the recorded limits.
Raw timer observations and independent measurements of worker RSS are
unavailable from these summaries. The reader cannot recover the full
vocabulary, uniquely split every output into pieces, or identify the
exact unfinished requests in a launch. A consistent ledger cannot establish
that a particular binary actually ran or that any other workload is faster.
The [offline memory planner](../docs/PLANNING.md) has a separate purpose.

## Preserving interruptions

The [measured ledger](../evidence/mac/replay.jsonl) contains two interruptions. Every complete pair is retained. If a session stopped after its cold result, that cold record is kept in the interruption entry. Both phases are repeated with a new worker. No warm result from a restarted process can be paired to a prior cold observation. The analyzer reconstructs the exact bytes of both partial ledgers and checks their original hashes. Unknown outcomes remain visible with null latency and zero credit. Timing comparisons use complete pairs, with the additional arrivals shown separately. Interruptions disqualify promotion.

Each interruption has one list of unobserved arrivals. Older cold
entries use `unobserved_cold_arrivals`. The [resume writer](resume_cpu.py)
uses `unobserved_arrivals` and names the phase. A surviving cold record
belongs to a warm interruption. The first workload must already exist
when an interruption is recorded. A later cold interruption may precede
the next draw, but a retained observation requires its own workload.
In the published ledger, 200 paired
arrivals, 10 unobserved arrivals and five retained unpaired arrivals
account for all 215 offers.

Run the following from the repository root. The test also checks that altering a partial ledger, orphaned record or interrupted task count invalidates the result.

```sh
python3 -m research.analyze evidence/mac/replay.jsonl
python3 -m unittest tests.test_ledger tests.test_cpu_contract
```

## Native Apple Silicon replication

The [first two eight-round panels](../evidence/mac/replication/report.json) used x86-64 libraries under Rosetta. Their saved plan names the analyzer and the draw program as they existed on that day. [The current draw reader](cpu_replication.py) accepts that old plan only with the original SHA-256 of the draw file and both raw panels. It runs the current, stricter analyzer on those raw observations. Both reconstructed results must match the original report. No historical digest or label is rewritten.

For an independent native build, compile the pinned shared libraries on Apple Silicon with Accelerate on, Metal and CUDA off. The only difference from the previous selection procedure is exclusion of the 16 earlier measured mixtures as well as the six original control and development mixtures. Use the same local Q4_K_M file and the four existing policies. Freeze this protocol and all control sources, test the seed-10 development control, then draw two disjoint panels of eight rounds before timing either one. Use the [same recorder](replay_cpu.py) and nominal budgets as before. Each complete panel has three sets of prefill and decode interruptions plus 320 scheduled requests. Each phase has 40 requests per arm, including every incorrect, late or rejected offer. Monitor lifetime peak RSS and the host wake timer for every phase. No GPU is active.

Keep earlier and native measurements separate. The full mixture is the unit of exclusion. The small task generator can repeat a prompt across mixtures. Within a panel, pair on the same mixture, phase and exact task. If an interruption check fails, retain it and stop before timing. The two panels are separate trials on one host. Require exact token, output and full-logit fingerprint agreement across all completed pairs, both positive lower paired limits and no quality or credited-task loss before considering a policy change. Comparisons across libraries, operating system load or binary architectures cannot establish a serving gain. No model recommendation or product runtime change follows from a library-only test.

The first native development control stopped before timing. All greedy tokens agreed but seven of eleven full-logit fingerprints differed. A diagnostic probe using the same libraries and `use_extra_bufts=false` matched all eleven. A second build with `GGML_CPU_REPACK=OFF` then passed the unchanged probe in all three development checks. This second build is the only ARM64 candidate for the two new panels. Keep all original failures. Do not change the production inference path on the strength of these pilot observations.
