# Can one instruction make the worker stop early?

**On Qwen3.5 0.8B, omitting a redundant tool selection sentence raised correct, on-time calls from 182 to 216 of 216 on one host and from 160 to 216 of 216 on another.** The 2B and 4B controls already passed all 216 tasks on each worker. No previously correct answer was lost. These are streamed lookup requests through the CPU server. No tool was executed. These tests measure response quality on a narrow task family. They cannot establish a scheduler speedup or an improvement on arbitrary agent tasks.

[Predeclared decision](../research/SELECTION.md) · [Experimental source](https://github.com/nazeeh111/Reflow/tree/02f4ce003dd1774cf0e81f44c59cfbdfaf5fdcb4/research) · [Build identity](../evidence/serving/selection-build.json) · [Four-panel regrade](../evidence/serving/selection-summary.json) · [Earlier comparison across engines](tool-choice.md)

## Isolating the change

[The build job](https://github.com/nazeeh111/Reflow/actions/runs/49027284115/job/150802699426) used Rust 1.91.1 and the same pinned Magnitude source and Reflow overlay. One arm retained an extra instruction that tells the model to choose a function. The other skipped that instruction when parallel calls were permitted and there was only one function before and after filtering. Both retained the required tool grammar. The client required one, two or three calls to that function in an exact order. No server counted calls in the request text or repaired an answer.

[The routing test at that revision](https://github.com/nazeeh111/Reflow/blob/02f4ce003dd1774cf0e81f44c59cfbdfaf5fdcb4/research/selection_test.rs) checked each adapter with a Qwen template in both builds, including serial and automatic controls. It did not instrument every grammar decision at inference time. The original tool-choice study used different workers. Only the present comparison isolates the instruction within Magnitude.

Each Linux job ran on four logical CPUs with only loopback networking. Panel A used an Intel Xeon 6975P-C, panel B an AMD EPYC 7763, the 2B control an Intel Xeon Platinum 8573C and the 4B control an AMD EPYC 7763. Each job fixed its own Q4_K_M file by SHA-256 across arms. The workload used a 4,096-token context, one slot, a prefill limit of 256 tokens, temperature zero and a 128-token output limit. No weights changed within a comparison.

Each panel had six fresh rounds with balanced worker order. Each round presented 18 requests in the same shuffled order on each worker, then repeated them on the same process. All 432 distinct initial request bodies were replayed in both arms and both passes, for 1,728 offers. These are 24 rounds with repeated measures. The 0.8B panels excluded all 210 distinct bodies in the earlier two jobs and did not overlap each other. Different protocols share the same underlying values within each round.

## Results by required call count

Each cell shows **original → grammar** out of 18, six rounds times three protocols. A required choice was mandatory on Chat Completions and Responses and named on Messages. Auto omitted the option. All automatic results matched on the sequence of function-name checks and integer arguments, ignoring generated IDs. The live grader required a complete stream, distinct IDs, the right name, count, arguments and order.

| Panel and pass | Required 1 | Required 2 | Required 3 | Auto 1 | Auto 2 | Auto 3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.8B A first | 18 → 18 | 5 → 18 | 14 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |
| 0.8B A repeat | 18 → 18 | 5 → 18 | 14 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |
| 0.8B B first | 18 → 18 | 0 → 18 | 8 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |
| 0.8B B repeat | 18 → 18 | 0 → 18 | 8 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |
| 2B first | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |
| 2B repeat | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |
| 4B first | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |
| 4B repeat | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 | 18 → 18 |

### Primary test of two required calls

The mean is the change in correct, on-time results per round of three protocols. Intervals use 4,000 whole-round paired bootstrap draws. Counting all 46,656 ordered resamples gave the same primary endpoints. A constant difference across six rounds produces a zero-width interval. It does not guarantee success on arbitrary prompts. First and repeated passes share the same values and are reported separately.

| Panel and pass | Gained | Lost | Lost correct | Mean change | 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.8B A first | 13 | 0 | 0 | 2.17 | [1.17, 3.00] |
| 0.8B A repeat | 13 | 0 | 0 | 2.17 | [1.17, 3.00] |
| 0.8B B first | 18 | 0 | 0 | 3.00 | [3.00, 3.00] |
| 0.8B B repeat | 18 | 0 | 0 | 3.00 | [3.00, 3.00] |
| 2B first | 0 | 0 | 0 | 0.00 | [0.00, 0.00] |
| 2B repeat | 0 | 0 | 0 | 0.00 | [0.00, 0.00] |
| 4B first | 0 | 0 | 0 | 0.00 | [0.00, 0.00] |
| 4B repeat | 0 | 0 | 0 | 0.00 | [0.00, 0.00] |

Three required calls also improved. Panel A gained four of 18 on each pass with a paired interval of [0, 1.33] additional credits per round. Panel B gained ten of 18 with [1, 2]. No other comparison changed the credit count. All panels passed the predeclared quality checks, including the controls.

## Time and resources

Every row covers 216 offers. Service time began with each client submission and included the gateway queue. The deadline was 60 seconds. Invalid passes include unstable sessions or a breach of the 10 GiB sampled tree RSS, 250 ms sampling gap or 50 ms host p99 wake limit. The RSS measure can double-count shared pages. All offers were completed with valid measurements. No VRAM was measured.

| Panel and arm | Credited | Incomplete | Late | Rejected | Invalid passes | p95 queue ms | p95 elapsed s | Max RSS GiB | Max p99 wake ms | Max startup s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.8B A injected | 182 | 0 | 0 | 0 | 0 | 0.218 | 2.97 | 1.501 | 5.36 | 230.75 |
| 0.8B A grammar | 216 | 0 | 0 | 0 | 0 | 0.235 | 2.71 | 1.347 | 5.53 | 4.26 |
| 0.8B B injected | 160 | 0 | 0 | 0 | 0 | 0.301 | 4.53 | 1.498 | 4.24 | 143.77 |
| 0.8B B grammar | 216 | 0 | 0 | 0 | 0 | 0.304 | 4.27 | 1.344 | 5.00 | 6.01 |
| 2B injected | 216 | 0 | 0 | 0 | 0 | 0.303 | 7.20 | 2.196 | 4.31 | 249.53 |
| 2B grammar | 216 | 0 | 0 | 0 | 0 | 0.273 | 6.66 | 2.069 | 5.26 | 11.77 |
| 4B injected | 216 | 0 | 0 | 0 | 0 | 0.312 | 18.72 | 3.859 | 4.77 | 151.03 |
| 4B grammar | 216 | 0 | 0 | 0 | 0 | 0.344 | 16.03 | 3.734 | 4.96 | 14.28 |

The first process in each panel used the original instruction. It paid the first kernel search and initialization cost. The later processes used the same kernel directory. Preparation was outside the per-request deadline. Startup is not matched, rendered prompts changed, effective cache state can differ and each new arrival depends on the previous completion. Neither boot times nor elapsed tails estimate a serving gain. Tuning payback is unknown.

## Scope of a release change

Only the exact 0.8B weight digest on CPU with 4,096 context tokens, one slot and 256 prefill tokens is eligible. Keep the original instruction for serial requests, multiple offered functions, allowed subsets, other weights, other devices and different context, concurrency or prefill values. Thread count, startup tuning and queue order do not change this prompt rule. The planner withholds research observations for nondefault performance settings and custom worker paths. The installed Magnitude checks use a two-second tuning budget and two CPU threads on macOS. Keep the upstream scheduler and state management. The research comparison and installed builds have separate identities. Release qualification requires the native template checks and three installed rounds on each OS with identical follow-up answers after stream interruption. The separate [CPU probe](REPLAY.md#numerical-cpu-probe) compares interrupted prefill and decode against new processes. An HTTP interruption alone cannot prove which internal step was running.

[Panel A](../evidence/serving/selection-08b-a.jsonl) · [Panel B](../evidence/serving/selection-08b-b.jsonl) · [2B](../evidence/serving/selection-2b.jsonl) · [4B](../evidence/serving/selection-4b.jsonl)

The [two-turn check](tool-return.md) also returned two synthetic results and verified the final JSON on all three APIs.

To reconstruct all four panels without downloading a model, run the following from a checkout.

```sh
python3 -m research.selection evidence/serving/selection-08b-a.jsonl evidence/serving/selection-08b-b.jsonl evidence/serving/selection-2b.jsonl evidence/serving/selection-4b.jsonl
```
