# Is it worth shrinking the KV pool to capture graphs?

**In the constrained simulation, keep the KV pages.** With the same initial 448 pages and eight slots, the adaptive policy with 1,024-token prefill chunks credited 325 of 992 warm offers when the allocator returned a slab, and 670 when it stayed pinned. With 256-token chunks it credited 744 in either case and never needed to return the slab. The real scheduler remains unchanged.

[Offline report](../evidence/simulation/results.html) · [Assumptions and sources](../research/SCENARIOS.md) · [Raw events](../evidence/simulation/replays.jsonl) · [Summary](../evidence/simulation/summary.json) · [Verified draw](../evidence/simulation/receipt.json) · [Reproduce](REPLAY.md#offline-simulation)

These are **simulated** counts with an assumed answer-validity flag. No Reflow NVIDIA inference, VRAM reading, device allocation, GPU logit comparison or end-to-end engine ranking occurred here. The [measured CPU results](validation.md) stand separately. The [GeForce protocol](../research/NVIDIA.md) still requires real hardware and tuned serving baselines.

## Corrected peak occupancy

The [per-grant audit](../research/POOLS.md) found 184 of 3,200 phases with a higher peak page count during admission than at the next launch boundary. The difference was one to eight logical pages. No group maximum, modeled physical charge, admission or deadline result changed. Use [the correction](../evidence/simulation/occupancy.json) for individual peaks.

## What was compared

[Commit a6802c6e](https://github.com/nazeeh111/Reflow/commit/a6802c6e4a6c90c1fbfa886e99704d8bc569a50b) froze the method. The [Linux job](https://github.com/nazeeh111/Reflow/actions/runs/49019217696/job/150776567970) ran in a loopback-only namespace. It saved the results of searching 41 settings on four development streams before drawing 32 new streams. Two panels of eight independent pairs crossed A cold with B warm and B cold with A warm. Every policy saw the same arrivals, lengths, initial history protocol, scripted validity, budgets and 16 outstanding places within a condition. The cold trace informed warm capture decisions without exposing the next workload.

Each reported row per phase covers 992 productive offers and 32 separate intentional interruptions. One answer per stream was marked invalid. Jobs which never ran stay in the denominator. Late and invalid counts can overlap. Queue percentiles include every productive offer, starting at scheduled arrival and including backpressure and initial capture. Rejections at arrival have zero wait. First-token and end-to-end percentiles cover completed productive tasks. Output tokens per second divide completed productive output by the full simulated phase duration, including interruption work. Each 95% interval uses 4,000 resamples of entire paired crossovers. The intervals describe variation across synthetic inputs. They do not cover uncertainty in the hardware model.

## Reference condition

The modeled headroom is 1,200 MiB after fixed allocations. A further 64 MiB must remain free. Peak counts the simulation's committed reservation plus transient workspace. The longest polling interval was 32 ms against the 50 ms bound. Real host scheduling delay, physical RAM and device-wide VRAM are unavailable.

| Policy | Cold credits | Warm credits | Cold / warm rejected | Warm p95 queue | Warm p95 end | Warm output tokens/s | Warm peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Serial | 89 | 89 | 352 / 352 | 5,682 ms | 6,445 ms | 101.4 | 592 |
| Batching | 510 | 510 | 43 / 43 | 1,636 ms | 2,676 ms | 278.8 | 928 |
| Small chunks | 442 | 442 | 61 / 61 | 1,767 ms | 2,809 ms | 265.6 | 832 |
| Prefix reuse | 563 | 671 | 38 / 31 | 1,266 ms | 2,294 ms | 318.4 | 928 |
| Fixed graphs | 697 | 723 | 9 / 6 | 1,133 ms | 1,960 ms | 366.7 | 1,040 |
| Fixed graphs and prefix reuse | 744 | 832 | 8 / 5 | 832 ms | 1,569 ms | 408.7 | 1,040 |
| Adaptive capture and prefix reuse | 563 | 815 | 38 / 6 | 911 ms | 1,639 ms | 400.2 | 1,040 |

The best simple control on development data used fixed graphs. Adding prefix reuse to those same fixed settings gained 47 timely completions cold and 109 warm, losing none. Mean differences per 31 offers were +1.47 [1.03, 1.94] and +3.41 [2.75, 4.03]. All four panel intervals excluded zero. This comparison assumes the same graph timing advantage across batch widths and a common synthetic prefix structure.

Adaptive capture lost 181 cold credits and 17 warm credits against the fixed combination. Per 31 offers the changes were −5.66 [−6.44, −4.81] cold and −0.53 [−0.88, −0.22] warm. Thirty cold and one warm valid completions disappeared. Effective hit counts differed on 51 cold and 32 warm offers. Static capture charged 4.096 simulated seconds across 32 cold streams. Adaptive capture charged 3.872 seconds in the warm phase. All warm adaptive interruptions occurred while queued. The fixed combination had nine warm prefill and 23 decode interruptions. Their different cancellation histories limit timing attribution.

## Matched physical return probes

Tuning can choose a configuration that never attempts to release anything. Four predeclared probes therefore kept an eight-request plan, 448 initial pages and prefix reuse. They ran outside the selection procedure. Both conditions had 1,000 MiB residual capacity. The only allocator difference was whether the simulated return restored usable bytes.

| Warm policy | Slab returned if requested | Slab stays pinned | Release attempts per condition |
| --- | ---: | ---: | ---: |
| 1,024 tokens, eager | 671 | 671 | 0 |
| 1,024 tokens, adaptive | 325 | 670 | 32 |
| 256 tokens, eager | 636 | 636 | 0 |
| 256 tokens, adaptive | 744 | 744 | 0 |

Both large adaptive cases paid 4 ms per attempt. In the return condition each stream surrendered 192 pages, or 336 MiB, before capture. The worker could then hold fewer simultaneous reservations. Rejections rose from 31 to 99. Queue p95 rose from 1.27 to 2.27 seconds. One job gained credit and 346 lost it. Seventy-two valid completions disappeared. The mean change was −10.78 [−12.25, −9.28] credits per 31 offers. The two panel intervals were [−11.75, −7.25] and [−13.38, −10.75]. Smaller chunks made capture possible without this sacrifice.

This compares the whole decision to release **and** capture against holding the allocation and falling back. It does not isolate a release instruction's latency. The large adaptive path also changed interruption history. All 32 controls were queued with a successful release, while the pinned case interrupted nine prefills and 23 decodes. The smaller adaptive path interrupted 32 prefills.

Even a failed attempt cost a credit. On warm seed `8384060724157219601`, request 15 finished at 1,898.853 ms in eager mode and 1,902.853 ms after the pinned attempt. Its deadline was 1,900 ms. Changing to smaller chunks in the return condition gained 419 credits but dropped two valid completions. On seed `7901858262884519572`, requests 26 and 27 had already missed their deadlines with large chunks. Indices start at zero.

## How robust was the selection?

Each pair below reports cold / warm credits. The first two columns use settings selected on development data, even when another policy later scores higher. The reverse-order test reuses the reference selection.

| Condition | Selected simple | Selected static, including the fixed combination | Adaptive |
| --- | ---: | ---: | ---: |
| Reference | 697 / 723 | 744 / 832 | 563 / 815 |
| Tight memory | 563 / 671 | 524 / 651 | 495 / 744 |
| Pinned slab | 563 / 671 | 524 / 651 | 563 / 670 |
| No graph benefit | 563 / 671 | 563 / 671 | 563 / 671 |
| Capture exceeds polling limit | 563 / 671 | 563 / 671 | 563 / 671 |
| Reverse simultaneous arrivals | 545 / 589 | 607 / 754 | 438 / 708 |

With tight memory the adaptive selection used smaller chunks. Relative to the selected static policy it gained 97 warm credits and lost four, for a net gain of 93, while losing 29 net cold. Nine valid completions disappeared warm and eleven cold. In the pinned case the adaptive selection used larger chunks. It lost one warm credit to simple prefix reuse. When graph replay offered no saving, or capture would violate the polling bound, neither strategy gained credit over prefix reuse.

## Would tuning pay back?

The complete search cost between 28.60 and 31.69 simulated minutes per independently tuned condition. Priming cost 90.705 ms per warm stream, reported separately. No adaptive strategy qualified for modeled payback against the selected static control.

The [frozen summary](../research/sim_summary.py) computes payback only for that adaptive comparison. As a separate calculation after review, apply the [same criteria](../research/SCENARIOS.md#selection-and-decision) to fixed graphs with and without reuse in the reference condition. Adding reuse saved a total of 18.696085 simulated seconds over 32 cold and warm runs. Charging the whole 1,716.118380-second search gives `ceil(1716.118380 × 32 / 18.696085)`, or **2,938 cold and warm runs** to break even at that average. This assumes the same mix and costs recur. It gives no measured hardware payback.

## Calibration checks and limits

[The independent checks](../research/sim_check.py) reuse the [vLLM Ladder measurements](https://github.com/GuyOnWifi/vllm-ladder/blob/94621b348442bbf46ed738a544de6bb1a280d1e2/README.md#results--benchmarking) for BF16 Qwen3 0.6B on an RTX 3060. At eight simultaneous requests, 128 input tokens and 64 output tokens, the modeled paged, prefix and graph totals were 621.6, 603.2 and 433.1 ms. The external medians were 661, 606 and 435 ms. Errors were −5.96%, −0.46% and −0.44%. Some timing inputs came from those same benchmarks, so these are arithmetic consistency checks. Reflow has no measured RTX 3060 result.

The [engine author's benchmark notes](https://easonhuang.dev/blog/llm_inference_engine#results-benchmarking) document how the client clocks differ after warmup. The Ladder client timed its own engine in process while the other engines were accessed over HTTP. Network framing and tokenization can affect the comparison. No ratio from that setup is treated as a matched Reflow result.

On [384 actual CPU arrivals](../evidence/serving/four.jsonl), a FIFO reconstruction kept each observed residual service time. Client dispatch order gave 70 aggregate credits versus 71 observed and changed 15 individual outcomes. Absolute p95 queue error was 27.63 seconds. With order inferred retrospectively from observed service starts, all individual outcomes agreed and p95 error was 6.82 ms. That reconstruction uses the answers to part of the timing question. It shows why scheduling order matters and cannot validate a forward performance prediction.

The [ownership model](../research/ownership/README.md) checks live references, device completion, physical return, capture peaks, address changes and numerical fallback separately. The simulated numerical fault is injected. [The actual CPU checks](validation.md#clean-checkout-replay-on-apple-silicon) compare greedy output and logit fingerprints after real interrupted work. Neither substitutes for a device-level GPU test.

## Does the result depend on the timing model?

**Four of six published median token gaps are faster than this model permits.** In the [Ladder online trials](https://github.com/GuyOnWifi/vllm-ladder/blob/94621b348442bbf46ed738a544de6bb1a280d1e2/README.md#results--benchmarking), paged, prefix and graph workers reported 9.0, 9.2 and 6.5 ms with random arrivals. With a shared prefix they reported 9.9, 8.7 and 6.9 ms. In our reference simulation, every successive output token must take at least 9.4 ms without graphs, or 6.7 ms with graphs. Even allowing for rounding, all three random medians and one shared median violate those floors. Agreement on closed batches cannot establish that the model predicts online performance.

We [checked sensitivity](../research/SENSITIVITY.md) by varying the eager and graph costs across the range of those medians. All six policies reproduced their original records before any costs changed. We then replayed the same 32 streams under each of four timing pairs without retuning. These 49,152 additional simulated offers include the interruption checks and add **zero independent streams**. The online medians include serving overhead, so substituting them is a stress test.

Each cell below gives **cold / warm** credits out of 992 for that phase. The first three policies use the reference budget. The last three use the constrained probes. The two large probes differ only in the allocator's ability to return the slab.

| Eager / graph ms | Fixed graphs | Fixed plus reuse | Adaptive plus reuse | Large pinned | Large returned | Small, no return needed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 9.4 / 6.7 original | 697 / 723 | 744 / 832 | 563 / 815 | 563 / 670 | 563 / 325 | 495 / 744 |
| 8.7 / 6.5 | 715 / 739 | 763 / 841 | 629 / 827 | 629 / 719 | 629 / 329 | 542 / 758 |
| 8.7 / 6.9 | 683 / 710 | 734 / 820 | 629 / 797 | 629 / 719 | 629 / 310 | 542 / 738 |
| 9.9 / 6.5 | 714 / 739 | 762 / 840 | 531 / 827 | 531 / 646 | 531 / 337 | 459 / 743 |
| 9.9 / 6.9 | 681 / 710 | 734 / 819 | 531 / 799 | 531 / 646 | 531 / 313 | 459 / 724 |

Across the four perturbations, adding reuse to fixed graphs gained 48–53 cold and 101–110 warm credits. Adaptive capture fell short of that combination by 105–231 cold and 13–23 warm. Returning the slab and capturing cost 309–409 net warm credits relative to keeping it pinned. Smaller chunks helped warm service but lost 72–87 cold credits against the large return policy. The Mac and the [isolated Linux replay](https://github.com/nazeeh111/Reflow/actions/runs/49032522831/job/150819640367) produced the same SHA-256 for the sensitivity results, `f8d389bd37d019542ce569e150ed1212d69e3c58c49ac38f7de2d5817d1c4d90`. The [counts and paired intervals](../evidence/simulation/sensitivity.json) include gains, losses, lost valid completions, rejected offers, capture costs and returns. These ranges describe the four chosen timing pairs. Other shapes, batch costs and arrival orders may change the ranking.
