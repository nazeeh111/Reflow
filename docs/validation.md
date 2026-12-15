# What finished correctly by deadline?

**Keep the default scheduler and FIFO queue. No runtime advantage has been demonstrated.** Reducing optional kernel search cut first-launch time on the two CPU hosts studied. Stock Magnitude benefited too. The short search remains optional. An increase in answer speed alone could not fix the observed wrong answers.

[Original CPU comparison](evidence.md) · [Decision criteria](acceptance.md) · [Source and protocol](../research/SERVING.md) · [Agent and queue statistics](../evidence/application-summary.json) · [GPU qualification still required](../research/NVIDIA.md)

The Linux serving comparisons use four logical CPUs per hosted runner. Compare settings within one job. Other sections identify the desktop platforms and Mac CPU probes separately. No VRAM was measured. Held-out draws use new values from specified task families. Fixed controls reuse known questions. No private project was used as a task. Each arrival, including a failed or late one, belongs in the denominator. Wake delay is measured by a host thread and does not quantify desktop frame time. Group or tree RSS can double-count shared pages. A sampled peak is a lower bound on the peak of that metric.

## Follow-up checks

| Experiment | What changed | Decision |
| --- | --- | --- |
| [Both Codex requests matched](planner-matched.md) | The two jobs answered all 72 tasks correctly. At each setting all 18 on A finished on time and none on B did. Both timing intervals on B included zero. | Keep 256. |
| [One clean Mac replay](heldout-mix.md) | Four of ten offers were correct. All ten were late, including three rejections. All 11 cancellation and reuse comparisons matched fresh predictions. | No deadline credits under this load. |
| [Native cancellation and re-evaluation](native-arm.md#does-cancellation-itself-change-a-prediction-at-the-same-batch-shape) | All 21 predictions after the first removal matched normal finish at equal batch shapes. Only 12 of 33 total records matched isolated fresh predictions. | No equivalence across shapes. |
| [Live slot reuse on the M4](native-api.md#can-a-cancelled-slot-be-reused-while-another-request-is-live) | All nine interrupted slots were reused before a survivor finished. The client read each replacement first. Of 36 correct answers, three qualified. | Logical reuse observed. No latency or physical memory claim. |
| [72 planner submissions with explicit decoding](planner-greedy.md) | All 72 were correct. The larger prefill step gained five deadline credits on AMD and none on Intel. Second requests differed. | Keep 256. |
| [72 planner submissions with normal client settings](planner-steps.md) | The 512-token step gained one timely answer on B and lost five correct answers on A. Every submission on A was late. | Keep 256. |
| [Three installed packages](qualification.md#three-platform-rehearsal-after-the-linux-instruction-change) | All three completed 108 checks each. Desktop plain arithmetic was 0/9. Structured arithmetic was 9/9. | Keep API and calibration scores separate. |
| [Prompt reuse on the Apple M4](native-api.md#does-reuse-explain-the-second-answer) | With default weight packing, nine repeats recovered a missing lookup with reuse on and none did with it off. | One known question cannot establish a speedup. |
| [Intermediate prefill step](intermediate.md) | At 384 tokens Reflow earned 109 of 192 credits. At 512 it earned 144 and stock earned 145. Some previously timely answers were late. | Keep 256 as the default. |
| [Linux follow-up on 1,080 tool requests](guidance.md) | Separate earned 360 credits. Repeat earned 288. The original request earned 180. | The tested two-second CPU profile passed the installer rehearsal. |
| [Apple M4 tool replies](native-api.md) | Disabling CPU repacking earned 71 of 72 credits against 63, with a lost first answer. | Keep the original buffer setting. |
| [Native Apple M4 CPU](native-arm.md) | Each policy earned 94 of 160 credits. All 960 pairs matched within the tested build. Changing buffer settings changed one reference token. | Keep current defaults. |
| [1,152 direct CPU offers](prefill.md) | 512 instead of 256 prefill tokens increased deadline credit but lost a correct answer on stock. | Keep 256. |
| [Larger launch](prefill.md#what-stopped-the-larger-launch) | Both pinned stock workers rejected 1,024 before drawing any inputs. | Stop unsupported profiles [before downloading](PLANNING.md). |
| [576 queued CPU requests](backlog.md) | One bypass earned five more credits on one host. On the second, the two differences coincided with order violations and canceled out. | Keep FIFO. |
| [Six Linux installations](host-calls.md) | Three first test suites missed a second call. | Preserve all failures. |
| [1,044 tool requests](hint-check.md) | The selected instruction answered all 348 correctly. Its two-call advantage over the repeated hint did not exclude zero. | This study qualifies no deployment. |

The [independent reconciliation](https://github.com/nazeeh111/Reflow/actions/runs/49390630649/job/152013560871) checked each file in the [six-job manifest](../evidence/qualification/linux-dispatch.json) against its original job output and SHA-256 archive digest. Two earlier attempts to read the logs failed. The successful reader checked the workflow archive. These were readbacks of the same jobs with no new inference.

## Real Codex tasks

On the [first planner exercise](project-check.md), the disconnected CLI ran the real source command and reported the correct KV byte estimate within the deadline on all three attempts. The single worker took 199.876 seconds to start before the first task. A [repetition on another host](project-check.md#repeat-on-the-installer-candidate) had three correct but late answers. The [paired follow-up](planner-steps.md) measured 61 correct answers and 33 deadline credits across 72 offers. The larger prefill step reduced task p50 on one host and lost correct answers on the other. The [decoding check](planner-steps.md#what-the-decoding-check-found) found that the normal client leaves sampling settings unspecified. A [separate controlled study](planner-greedy.md) matched all 36 pairs of first-request bodies and measured shorter waits for the first visible fragment at 512 in each pair. A [third study](planner-matched.md) also matched the second call. The earlier timing result repeated on one job. The other job missed every deadline. The studies had different questions and host assignments. They cannot attribute a change in correctness to the sampling settings. These command checks are separate from the arithmetic and diagnosis exercises.

[First pilot](../evidence/agent/codex-pilot.jsonl) · [Paired run](https://github.com/nazeeh111/Reflow/actions/runs/48961265387) · [Paired observations](../evidence/agent/codex-pairs.jsonl) · [Reconstruction](../evidence/agent/codex-pairs-summary.json)

On a Xeon 6973P-C, Codex CLI 0.177.1 had to read a random local file and return either its ticket or the ticket and a sum. Each phase covered eight files, four tasks of each kind. The CLI ran in a new isolated profile with a read-only shell. The client, gateway and worker were unprivileged in a network namespace containing only loopback. Each credited exercise required the verified file contents in successful tool output, at least two complete local Responses calls, an unchanged input and an exact final answer. The grader preserves hashes and execution outcomes. It omits the transcript, arguments and shell output.

The Qwen3.5 4B Q4_K_M model, 32,768-token context, one slot, greedy decoding and initial kernel directory were matched. Preparing the common snapshot took 216.40 seconds. The cold clock started before worker launch and the warm clock covered a new agent invocation on the same worker. Deadlines were 90 seconds cold and 60 seconds warm. All 32 attempts met both the 10 GiB RSS and 50 ms p99 wake limits. All returned before the deadline, including incorrect answers. There were no rejected calls.

| Worker | Phase | Correct by deadline | Wrong | p50 task | p95 task | p95 queue per call | Output tokens/s¹ | Peak RSS | Worst p99 wake |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Magnitude | Cold | 5/8 | 3 | 39.30 s | 45.46 s | 1.02 ms | 1.20 | 4.16 GB | 2.35 ms |
| Reflow | Cold | 5/8 | 3 | 37.69 s | 39.23 s | 0.92 ms | 1.25 | 4.16 GB | 2.17 ms |
| Magnitude | Warm | 5/8 | 3 | 13.45 s | 15.00 s | 1.03 ms | 3.52 | 4.26 GB | 4.68 ms |
| Reflow | Warm | 6/8 | 2 | 11.69 s | 13.09 s | 1.30 ms | 4.06 | 4.26 GB | 3.87 ms |

¹ Nearest-rank p50 of total output tokens divided by whole task time. The latency p50 uses the same convention. With eight tasks p95 equals the slowest observation. Memory is in decimal GB.

All 11 failures followed a successful read of the ticket and numeric field. They occurred on the arithmetic task. The 95% paired interval for the change in credit per task was [0, 0] cold and [0, 0.375] warm. One changed final answer in one warm round accounts for the difference. This cannot establish a benefit.

The pilot had four correct but late results on an EPYC 7763 and different initial payloads. In the paired trial the original CLI payloads again differed. The instrument sent a single frozen, tool-free CLI starting request for each file to both workers. All eight initial wire hashes matched in each phase. Later requests retained real tool IDs and results. None of the full request sequences were byte-identical. Input token counts matched throughout only three of eight pairs per phase. Reported hit counts matched in every pair. The raw trial did not collect the later instruction experiment's pre-instruction hash. Its comparison field is unavailable. These are end-to-end agent observations. They cannot isolate an engine speedup.

In a post hoc analysis, Reflow finished sooner on all eight tasks per phase. Mean paired time savings were 2.30 seconds cold and 1.73 seconds warm. Gateway observation of a text or function argument delta on the matched first call was earlier by 899 ms cold and 867 ms warm on average. This includes tool arguments that a user might never see. Stock used its trace provider pointed at a closed local endpoint. Reflow never starts that exporter. The software difference and later unmatched requests prevent attributing this pattern to the scheduler.

## Disconnected coding task

On [16 unseen Python fixtures](code-tasks.md), the same 4B weights produced no exact diagnosis in 32 attempts through Reflow and 32 through stock Magnitude. On 56 attempts the agent read the file and ran the reproducer successfully. Five tasks timed out and three lacked usable final evidence. All 64 count. Two earlier setup jobs with no calls remain separate. The memory planner shows the Reflow denominator alongside the file-test results.

A [separate prompt trial](code-tasks.md#format-instructions-and-examples-on-a-fixed-worker) tested 16 new bugs on the same Reflow worker. With added format instructions and examples, 19 replies contained the full expected answer and one matched exactly. That answer missed its deadline. None of the 64 offers earned credit.

On [another 16 modules](extraction.md), a separate JSON-only request returned 23 of 32 exact diagnoses by deadline. The paired direct answers scored zero. One job had three CLI timeouts and one invalid event transcript. The other had every call complete. This strategy failed the two-job rule and is absent from the default profile.

## Prompt quality with the worker fixed

[Run](https://github.com/nazeeh111/Reflow/actions/runs/48964333735) · [Raw data](../evidence/agent/codex-check.jsonl) · [Summary](../evidence/agent/codex-check-summary.json)

This follow-up used the same Reflow 4B executable on both sides. Eight fresh file-and-sum tasks ran on a Xeon 6975P-C, with the same cold and warm budgets. A [generic instruction](../research/SERVING.md#arithmetic-instruction-control) asked for a read-only calculation to check the answer. All eight initial request hashes matched before the instruction in each phase. No full input was matched after it. The CLI made additional calls. A command count alone cannot verify the method used in the shell.

| Phase | Original | With instruction | 95% paired credit change per file | Mean added time |
| --- | ---: | ---: | ---: | ---: |
| Cold | 4/8 | 8/8 | [0.125, 0.875] | 9.48 s |
| Warm | 5/8 | 6/8 | [−0.25, 0.50] | 11.17 s |

All attempts were eligible and within deadline, with no rejected calls. One original warm success was lost. The instruction stayed out of the default profile. These changes belong to the prompt, independent of serving speed.

### Repeating the arithmetic test

[Disconnected run](https://github.com/nazeeh111/Reflow/actions/runs/49011296157) · [Measurements](../evidence/agent/codex-check-repeat.jsonl) · [Regrade](../evidence/agent/codex-check-repeat-summary.json) · [Protocol](../research/SERVING.md#repeat-of-the-instruction-control)

A second Xeon 6975P-C job kept the 4B worker, prompts, settings, task order and grading rules fixed and drew eight new files. Kernel preparation took 180.87 seconds. The experiment changed only the instruction within each pair. All 32 attempts met the time and resource budgets. No call was rejected. The original CLI requests differed in every pair. All initial request hashes matched after freezing and before the instruction. The instruction changed every initial wire request.

| Prompt | Phase | Correct by deadline | p95 task | p95 queue per call | Median tokens/s | Peak tree RSS | Worst p99 wake | Later tool returned sum |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | Cold | 7/8 | 35.65 s | 0.967 ms | 1.52 | 4.16 GB | 3.13 ms | 0/8 |
| With instruction | Cold | 7/8 | 54.61 s | 0.966 ms | 2.89 | 4.47 GB | 2.67 ms | 3/8 |
| Original | Warm | 7/8 | 10.35 s | 0.876 ms | 4.55 | 4.26 GB | 2.70 ms | 0/8 |
| With instruction | Warm | 8/8 | 27.07 s | 0.975 ms | 5.37 | 4.94 GB | 3.09 ms | 4/8 |

The last column counts a successful command returning only the expected decimal sum after the ticket and input number had already appeared in successful tool output. All seven such attempts ended with a correct final answer. A command could echo a guessed number. This observation cannot establish the method of calculation, and it earns no credit by itself.

The instruction gained one cold answer and lost one, for a 95% paired credit interval of [−0.375, 0.375] per task. It gained one warm answer, with interval [0, 0.375]. It added an average of 13.12 seconds cold [10.37, 15.79] and 10.65 seconds warm [8.21, 13.32]. The earlier cold advantage did not repeat. Keep this separate from runtime gains and leave the default agent prompt unchanged.

## Protocol and repeatability checks

The [first Qwen3 fallback test](../evidence/agent/llama-initial.jsonl) passed nine of twelve. It failed Responses tools, Messages schema and Messages tools. The [adapter correction](../runtime/llama.patch) fixed delivery of the schema and event ordering. The [next fallback test](../evidence/agent/llama-patched.jsonl) passed twelve. The first [0.8B Magnitude test](../evidence/agent/magnitude-unguided.jsonl) failed all three tool cases. Protocol support does not guarantee a correct call from every model.

Three separate runs using the 4B worker each passed all twelve live streaming checks covering text, JSON, ordered tools and cancellation followed by a checked response on each endpoint. Each also completed a real disconnected file-and-sum task. Elapsed agent times were [16.73 s](https://github.com/nazeeh111/Reflow/actions/runs/48950414666), [17.06 s](https://github.com/nazeeh111/Reflow/actions/runs/48951362819) and [68.52 s](https://github.com/nazeeh111/Reflow/actions/runs/48952444737). These checks had no performance credit threshold.

The [separate six-task repetition](../evidence/agent/qwen35-4b-v3.jsonl) passed three of three lookups and two of three sums. The last answer was wrong. Earlier attempts include a 0/6 fallback result, 1/6 with 2B, and 3/6 and 5/6 with 4B under earlier file-read evidence rules. The first rule required an unrequested number on ticket lookups. A later rule missed evidence spread across separate commands. These attempts are [preserved as recorded](../evidence/agent). They do not form a model ranking or a comparison between serving implementations.

A later confirmation held **one [revision](https://github.com/nazeeh111/Reflow/commit/34915531a72e88c59d7482ddf3a408f2173c4c28), one worker digest and one Codex executable** fixed across three clean jobs. Each API passed all four streaming checks in each job, including exactly one observed interruption per cancellation check. The separate file task passed **two of three** times. The [first](../evidence/agent/qwen35-4b-confirm-1.jsonl) returned a wrong final answer after four successful shell commands and five complete Responses calls. The [second](../evidence/agent/qwen35-4b-confirm-2.jsonl) and [third](../evidence/agent/qwen35-4b-confirm-3.jsonl) returned the correct answer. The respective agent times were 52.20, 25.75 and 69.45 seconds on EPYC 9V45, 9V45 and 7763 hosts. The three earlier successful smoke runs came from different revisions. The frozen check fails the three-consecutive-pass agent criterion.

The [later package candidate](https://github.com/nazeeh111/Reflow/commit/482caec6b7310d007214d2b7ccad0651b5c0aaaf) again passed 36 of 36 API probes. The three fresh jobs used the same weights, executable and Codex hashes. Each ran the read-only ticket and sum exercise with only loopback. All three read the input and completed two Responses calls. The [first job](../evidence/agent/qwen35-4b-candidate-1.jsonl) returned the ticket but missed the exact answer in 68.63 s on an EPYC 7763. The [second](../evidence/agent/qwen35-4b-candidate-2.jsonl) and [third](../evidence/agent/qwen35-4b-candidate-3.jsonl) passed in 17.32 and 18.08 s on Xeon 6975P-C hosts. These are version-specific smoke tests, separate from matched performance comparisons.

### Ordered calls with different arguments

The [paired worker check](tool-choice.md) tested 864 requests across two CPU hosts. Portable CPU answered 432 of 432 correctly. The original Magnitude worker answered 304 of 432 correctly. Every stream completed, but 128 answers stopped after the first requested lookup. The jobs varied both tool choice and the requested number of calls. The outcome helps choose a worker for one task family. It cannot isolate a serving gain.

A [second, same-engine comparison](tool-instruction.md) isolated a redundant prompt instruction. On the two 0.8B panels the number of correct, timely results rose from 182 and 160 to 216 of 216 each. Both larger controls tied without losing a correct answer. Prompt lengths and actual cache use can differ. This is an improvement on a specific tool-use task, separate from a serving performance claim.

### Returning both results

The [two-turn compatibility test](tool-return.md) sent two different synthetic results under their original call IDs and requested a structured answer. Both 0.8B workers passed all six pairs on all three APIs. The 36 exchanges comprised 72 completed requests. The first Magnitude startup took 171.83 seconds, separately from the exchange deadline.

## Installed applications

A [matched rehearsal](qualification.md#three-platform-rehearsal-after-the-linux-instruction-change) at bc6fa0f passed all three installer jobs, including 18 prefill and decode interruptions, with each package digest checked at build, installation and staging. Use the released CHECKS.json for the exact installer you download. Earlier results and failures follow.

[Two later Linux panels](linux-calls.md) retained an installation failure and compared the repeated-call instruction on the same binary. The original answered 141 of 144 double calls correctly and the instruction answered 144. Both intervals included zero.

[Imported Qwen3 0.6B calibration](qualification.md#why-did-the-06b-calibration-show-no-time) returned unexpected text for every original arithmetic prompt. On the same Ubuntu worker build, a separate JSON schema probe scored 15 of 15 including 12 new problems. These observations concern output format, independent of serving changes.

The [full-context installation report](qualification.md) includes two memory refusals and the first 4,096-token rehearsal. With the same 0.8B file the Linux package passed its mixed tool checks. The Mac and Windows packages each stopped after three missing second calls. The result persisted with separate cache partitions and before cancellation. See the release checks for outcomes on the downloaded version.

A [second system instruction on two specific builds](repeat.md) increased correct two-call answers from 54 to 141 of 144 on Windows and 78 to 141 of 144 on Mac. Windows passed the timing conditions. The Mac runners earned zero credits in both conditions. Every primary panel had a longer median task time with the hint. The experiment retained all six remaining omissions, all 1,248 requests and the original installer failures.

The historical rehearsals below predate the 4,096-token instruction change. For the downloaded revision use the release's `CHECKS.json`. Both 0.8B workers must now complete three rounds at 4,096 tokens on every OS. A capacity refusal stops qualification.

[Build](https://github.com/nazeeh111/Reflow/actions/runs/48989446377) · [Installation run](https://github.com/nazeeh111/Reflow/actions/runs/48989646753) · [Recorded checks](../evidence/installed.json) · [Recount](../tests/test_install_evidence.py)

This rehearsal installed the native packages built at [1eaaeb83](https://github.com/nazeeh111/Reflow/commit/1eaaeb836b39bc4dee5bcfbf57f0a21362d2ae5b). On each OS the installer test launched the installed CLI and CPU workers and checked the desktop at three window sizes. Each worker completed three consecutive mixed suites. Each suite sent text, schema and ordered tool requests in concurrent waves to Chat Completions, Responses and Messages, then interrupted each protocol separately and checked the next answer against its reference.

| System | Qwen3 0.6B, llama.cpp | Qwen3.5 0.8B, Magnitude | Qwen3.5 0.8B, Portable CPU |
| --- | ---: | ---: | ---: |
| [Ubuntu 24.04 x64](https://github.com/nazeeh111/Reflow/actions/runs/48989646753/job/150681107391) | 36/36 | 27/36 | 36/36 |
| [macOS 15 arm64](https://github.com/nazeeh111/Reflow/actions/runs/48989646753/job/150681107422) | 36/36 | 27/36 | 36/36 |
| [Windows x64](https://github.com/nazeeh111/Reflow/actions/runs/48989646753/job/150681107437) | 36/36 | 27/36 | 36/36 |

All 27 failures were the same missing second lookup through Magnitude. The grader saw the first call with the correct integer and a complete stream. The portable path passed with the identical 0.8B weight hash. For the released packages, consult the accompanying `CHECKS.json` file. It records each worker and round for those exact bytes, including the workload dimensions. These are compatibility checks, with runtime-specific prompt and decoding paths. They give no isolated speed comparison. The [installer check](../tools/installed.py) now blocks publication on every missed lookup or other protocol failure. The unmodified [conformance command](REPLAY.md#live-mixed-workload-and-cancellation) fails on every missed lookup.

Each test allowed one active request. Linux and Windows used a context of 4,096. The small Mac runner refused the initial 0.8B plan. Its 0.8B tests used a context of 1,024, prefill of 16 and a 384 MiB host reserve, with two threads for Magnitude. Two [earlier](https://github.com/nazeeh111/Reflow/actions/runs/48974410241) [runs](https://github.com/nazeeh111/Reflow/actions/runs/48977147464) had positive application estimates followed by a native memory refusal. [A further attempt](https://github.com/nazeeh111/Reflow/actions/runs/48981804251) encountered a change in capacity before launch. Memory fit is a forecast. A refusal cannot qualify that worker.

### Mac launch uncertainty

A [second installation rehearsal](https://github.com/nazeeh111/Reflow/actions/runs/49013357890) at [7432af6b](https://github.com/nazeeh111/Reflow/commit/7432af6bafab35edafc7cf0ab4e7cdadb0a924b7) exercised the receipt checks. The [report reconstructed from those jobs](../evidence/installer-rehearsal.json) matched the SHA-256 printed by the [staging step](https://github.com/nazeeh111/Reflow/actions/runs/49013357890/job/150760198916). Of 288 checks that ran, 270 passed. All 18 missed lookups were on Magnitude. The 36 planned Mac Magnitude checks did not run because the worker refused admission. Both portable paths passed on every system.

The [Mac measurements](../evidence/mac/admission.json) below cover six small-runner attempts using the same 0.8B weights. Margin is the app's estimate of available RAM minus the forecast and a 384 MiB host reserve before fetching. Native required and available bytes are from the worker's later admission stage. The stages use different memory accounting and sample times. A dash means the worker did not emit a figure.

| Job | Context | Prefill | Estimated margin | Native required | Native available | Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [1](https://github.com/nazeeh111/Reflow/actions/runs/48974410241/job/150632399002) | 2,048 | 64 | 182.47 MiB | 1,414,850,366 | 1,386,201,088 | Native refusal |
| [2](https://github.com/nazeeh111/Reflow/actions/runs/48977147464/job/150641175432) | 1,024 | 16 | 133.63 MiB | 1,413,845,488 | 1,392,050,176 | Native refusal |
| [3](https://github.com/nazeeh111/Reflow/actions/runs/48981804251/job/150656177140) | 1,024 | 16 | 37.78 MiB | — | — | Later app refusal |
| [4](https://github.com/nazeeh111/Reflow/actions/runs/48986434283/job/150671062098) | 1,024 | 16 | 139.61 MiB | — | — | Started |
| [5](https://github.com/nazeeh111/Reflow/actions/runs/48989646753/job/150681107422) | 1,024 | 16 | 87.92 MiB | — | — | Started |
| [6](https://github.com/nazeeh111/Reflow/actions/runs/49013357890/job/150757830582) | 1,024 | 16 | 139.28 MiB | 1,413,845,488 | 1,386,823,680 | Native refusal |

The original forecast marked all six likely. Success and refusal overlapped. For this exact Mac CPU model and worker, the [planner](../reflow/plan.py) treats less than 256 MiB of remaining margin as uncertain. This rounds above the largest observed margin and leaves the raw byte estimate intact. All six samples now return unknown, including the two successful launches. This is a conservative rule derived from these observations. It has no demonstrated prediction accuracy on other machines.

The app estimates headroom with [macOS vm_stat](https://github.com/apple-oss-distributions/system_cmds/blob/main/vm_stat/vm_stat.c). The [pinned worker](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/seismic/discovery/src/host/macos/memory.rs) also considers operating-system reserves, clean file pages and compression. The app cannot guarantee which pages will be reclaimable at launch. The installer check now runs the lighter portable path first on the Mac, stops it and measures capacity again before testing Magnitude with the same context and prefill. File pages may already be cached. No timing comparison follows from that order.

The [next installer rehearsal](https://github.com/nazeeh111/Reflow/actions/runs/49014848186) at `482caec6` tested the revised planner and the changed order. In the [Mac job](https://github.com/nazeeh111/Reflow/actions/runs/49014848186/job/150762568012), the initial Portable CPU check reported 3,421,192,192 bytes available. The subsequent Magnitude check reported 3,602,448,384, with 2,780,664,064 estimated plus a 384 MiB reserve. Both workers started with a 1,024-token context. All three platforms again recorded 36/36 for each portable route and 27/36 through Magnitude. A separate reconstruction of the [check report](../evidence/installer-candidate.json) matched the [staged checksum](https://github.com/nazeeh111/Reflow/actions/runs/49014848186/job/150765829397). One later success says little about the overall error rate.

## Clean-checkout replay on Apple Silicon

[Two additional matched panels](fallback.md) tested 16 new mixes, with six integrity trials and 640 scheduled arrivals. Every policy tied on deadline credit. The test used the local Rosetta CPU library.

The [verified checkout](../evidence/mac/recheck-commit) [passed 115 tests](../evidence/mac/recheck-tests.txt) before a fresh build of the x86-64 library probe. An [interrupted attempt](../evidence/mac/recheck-interrupted.jsonl) left a configuration header only. It ended before timed work. The [completed retry](../evidence/mac/recheck.jsonl) starts with the same configuration hash. A cancelled sequence had seven committed KV positions in the decode check and two in the prefill check. Neither retained any position. Both follow-up checks had zero stale hits. A separate three-token prefix reuse control passed alongside the surviving live sequence. Greedy output and logit fingerprints matched the references and the library identities remained stable.

The [one-round timing report](../evidence/mac/recheck-summary.json) covers five cold and five warm arrivals on the heavily loaded M4 under Rosetta. Four cold and three warm were rejected. All ten missed their deadlines. One warm answer was correct. Both phases stayed within their sampled resource budgets. This fixed-seed replay checks integrity and accounting. Its zero credits do not predict native performance.

A [fresh clone](../evidence/mac/candidate-commit) of the package candidate [passed 141 tests](../evidence/mac/candidate-tests.txt) and [three consecutive numerical controls](../evidence/mac/candidate.jsonl) with the same pinned library and model identities. Each cleared seven positions at decode and two at partial prefill. The surviving request, three-token reuse and both follow-ups matched fresh references. [Five timed offers per phase](../evidence/mac/candidate-summary.json) produced three correct answers cold and three warm, with no rejections. All ten finished too late for credit. Peak worker RSS was 705,036,288 bytes. The p99 wake delays were 109.94 and 6.74 ms respectively. This is a fixed-seed check on a loaded M4 under Rosetta.

## Input matching before a GPU comparison

The [CPU prompt checks](../research/NVIDIA.md#did-the-engines-receive-the-same-tokens) found a 14-token difference on both required-tool requests. Applying the native instruction to the reference template restored all eight token sequences. The [vLLM HTTP renderer](../research/NVIDIA.md#real-vllm-http-rendering) reproduced those exact IDs after the same change. The receiving API confirmed all four checked decoding parameters and both nondefault controls. The [larger CPU check](../research/NVIDIA.md#how-far-the-cpu-comparison-reaches) matched all 320 workload inputs, nine interruption and follow-up prompts, and 48 vLLM launch configurations. Neither CPU check ran vLLM inference. GPU throughput, capacity and numerical equivalence remain unverified.

## Matched direct engine controls

Both follow-ups used a Xeon 6975P-C with Qwen3.5 0.8B Q4_K_M, a 4,096-token context, 256 prefill tokens and one planned conversation. Five paired rounds covered 40 tasks per worker per phase. Cold requests began after a fresh process became ready. Warm replay used that process's own history. The starting kernel files came from separately verified copies of the same calibrated directory. Native code could still add records during a run.

| Control | Cold credits, stock / Reflow | Warm credits, stock / Reflow | 95% change per cold round | 95% change per warm round |
| --- | ---: | ---: | ---: | ---: |
| [Same initial kernel snapshot](../evidence/serving/frozen-summary.json) | 36 / 36 | 36 / 36 | [0, 0] | [0, 0] |
| [Snapshot and prompt reuse disabled](../evidence/serving/no-reuse-summary.json) | 36 / 35 | 35 / 35 | [−0.6, 0] | [0, 0] |

[With reuse](../evidence/serving/frozen.jsonl), reported cache counts agreed for 29/40 cold and 31/40 warm requests. Exact output hashes agreed on 37 and 35. [With reuse disabled](../evidence/serving/no-reuse.jsonl), all 160 arrivals had zero reported hits. Reflow lost credit on an answer formatted as `79.0` instead of `79`. The exact rule stayed fixed. Output hashes agreed on 38 of 40 each phase. Each study passed 12 fresh-process comparisons after interruption. These comparisons test observed results, and cannot establish allocator safety for unobserved state.

## Time to ready

[Initial run](../evidence/serving/startup-initial.jsonl) · [Corrected run](https://github.com/nazeeh111/Reflow/actions/runs/48955352398) · [Raw observations](../evidence/serving/startup.jsonl) · [Summary](../evidence/serving/startup-summary.json)

The initial timeout clock incorrectly included startup in the read timeout. All 160 cold arrivals failed and remain in the record. Those failures also changed warm history. Use only launch times from that study. On its Xeon 6975P-C host Reflow's median readiness was 235.76 s with 60 seconds of kernel search and 177.08 s with two. Magnitude took 235.01 s and 177.40 s.

The corrected study on an EPYC 9V45 kept startup in the deadline, starting the stream timeout only after readiness. Every trial began with an empty kernel directory. The filesystem cache was uncontrolled. Five rounds compared four settings with identical draws per round, 40 arrivals per worker and setting in each phase. Cold deadlines were 132 and 138 seconds, warm deadlines 12 and 18 seconds. The resource limits were 6 GiB RSS and 50 ms p99 host wake delay.

| Worker | Search | Median readiness | Correct cold | Late cold¹ | Credited cold | Credited warm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Magnitude | 60 s | 127.71 s | 30 | 13 | 22 | 31 |
| Magnitude | 2 s | 69.56 s | 31 | 0 | 31 | 32 |
| Reflow | 60 s | 127.47 s | 31 | 10 | 24 | 31 |
| Reflow | 2 s | 68.62 s | 31 | 0 | 31 | 31 |

¹ Includes wrong answers. No rejection, worker failure or ineligible phase occurred in the corrected study.

For Reflow the shorter search reduced mean time to readiness by 60.40 s, with a 95% paired interval of 58.04–63.49 s. The corresponding change in cold credits was [0, 3.4] per round. Both warm settings earned 31. Stock also improved with the shorter search. Comparing Reflow directly to stock at two seconds gives equal cold credit and one lost warm answer. No overlay gain or tuning payback is established. Choose `--tuning-seconds 2` to try a separate cache on your machine. This only limits optional search, and does not bound total startup.

## Memory fit and calibration

The memory estimator runs before downloading a model. Its group RSS comparison includes shared pages counted by each process. The protocol exercises an interrupted download, a resumed range transfer, digest verification, startup and six local arithmetic checks at two concurrent requests and a context of 4,096. The table reports decimal GB. These are small individual checks. They cannot estimate false-positive rates for other devices, GPU backends, prompt lengths or levels of concurrency.

| Submission | CPU | Forecast | Peak during setup | Peak during service | Calibration |
| --- | --- | ---: | ---: | ---: | ---: |
| [0.8B original](../evidence/serving/product-initial.jsonl) | Xeon 6975P-C | 1.41 | 2.76 | 1.56 | 0/6 |
| [0.8B revised](../evidence/serving/product-08b.jsonl) | Xeon 6973P-C | 3.02 | 2.77 | 1.56 | 6/6 |
| [4B revised](../evidence/serving/product-4b.jsonl) | Xeon 6975P-C | 6.71 | 4.04 | 4.38 | 6/6 |

The original forecast underestimated startup. The CPU planner now includes a separate Magnitude startup allowance of at least 1.5 GiB or one weight file, whichever is larger. Local calibration disables extended reasoning for short numeric answers and fails truncated responses. These changes affect planning and the calibration prompt. They do not improve serving credit by themselves.

## Admissions under load

The [direct controls](#matched-direct-engine-controls) exclude the application queue. Here the measured path includes the gateway. Traffic arrives in two waves of four, 300 ms apart. Single-turn tasks have deadlines of 12 seconds for text and JSON or 18 seconds for tools. Queue time is recorded at ingress and includes request parsing. A client timeout before headers leaves queue time unknown. All tasks retain their original arrival time. The cold and warm phases begin after worker readiness. Startup and kernel preparation costs are reported separately. The RSS and wake thresholds match the corrected launch study.

In the two revised three-round product tests, a queue capacity of one rejected 27/48 arrivals with 0.8B and 30/48 with 4B. Capacity eight rejected none. Credits increased from 18 to 36 for 0.8B and 18 to 32 for 4B. All 48 answers were correct in the latter eight-place run, but 16 were late. This exploratory result motivated a direct test of pending work order.

The [development comparison](../evidence/serving/admission-4b.jsonl) with 4B on a Xeon 6973P-C credited 43/80 FIFO and 53/80 deadline-ordered tasks across both phases. Both methods returned 80 correct answers. The 95% paired intervals for the changes per round included zero, [−0.4, 1.6] cold and [0, 2.8] warm. Two ten-round confirmations used fresh draws on EPYC 7763 hosts. Each row below covers 80 arrivals per method. The gateway returned no explicit rejections. Timeout counts reflect the 30-second socket timeout. They are included among failures. Observed completions can exceed 30 seconds when data continues arriving.

| Reuse | Phase | FIFO / deadline correct | FIFO / deadline timeouts | FIFO / deadline credits | 95% paired credit change |
| --- | --- | ---: | ---: | ---: | ---: |
| [Enabled](../evidence/serving/admission-reuse.jsonl) | Cold | 33 / 38 | 42 / 36 | 0 / 0 | [0, 0] |
| Enabled | Warm | 67 / 66 | 3 / 4 | 25 / 20 | [−1.8, 0.6] |
| [Disabled](../evidence/serving/admission-disabled.jsonl) | Cold | 32 / 33 | 44 / 43 | 0 / 0 | [0, 0] |
| Disabled | Warm | 33 / 29 | 45 / 47 | 0 / 0 | [0, 0] |

Cold interruptions changed warm history. In the reuse-enabled warm comparison, reported cache counts matched on 52/80 pairs. With reuse disabled all reported counts were zero, but timed-out calls can lack usage entirely. Historical gateway disconnect counts exceeded client timeouts by eight across the two confirmations. The gateway could count a close after a terminal SSE frame as a cancellation. A regression test reproduced this on all three APIs and the counter now excludes those closes. The original counters remain unchanged. We cannot assign each historical close to a particular request. The earlier advantage did not repeat. FIFO remains the default. The opt-in `--queue-order deadline` uses the soft `X-Reflow-Target-Ms` for pending work. `X-Reflow-Timeout-Ms` remains the independent hard timeout. Neither policy preempts a live request.

## Active requests

[First raw observations](../evidence/serving/slots.jsonl) · [Summary](../evidence/serving/slots-summary.json) · [Run](https://github.com/nazeeh111/Reflow/actions/runs/48961799824)

On a Xeon 6975P-C the 4B worker always planned for two conversations. Each launch started from a verified copy of one 176.82-second kernel calibration. The FIFO gateway admitted one or two active requests. The six rounds used identical input bodies within each pair. The transport observation limit increased to 180 seconds to retain late arrivals. Deadlines stayed unchanged. All 384 arrivals returned correct answers, with no rejections or timeouts, and all 48 phases met resource limits.

| Prompt reuse | Phase | Credits with one / two active, of 48 each | p95 queue with one / two active | 95% change, one minus two per round |
| --- | --- | ---: | ---: | ---: |
| Enabled | Cold | 18 / 25 | 22.95 s / 17.60 s | [−1.83, −0.17] |
| Enabled | Warm | 36 / 38 | 14.96 s / 13.30 s | [−1.17, 0.33] |
| Disabled | Cold | 20 / 26 | 21.48 s / 18.28 s | [−1.67, −0.33] |
| Disabled | Warm | 27 / 25 | 22.25 s / 17.54 s | [0, 0.67] |

Two active requests improved cold credit in aggregate. Warm results were inconclusive. All input token counts matched. With reuse disabled all output hashes matched too. With reuse enabled, three warm output hashes differed only in JSON whitespace. The grader accepted every answer. Effective hit counts differed on five cold and eight warm requests. This is an admission setting comparison on one worker, separate from any gain against stock Magnitude.

### Two or four active requests

[Four-conversation observations](../evidence/serving/four.jsonl) · [Summary](../evidence/serving/four-summary.json) · [Run](https://github.com/nazeeh111/Reflow/actions/runs/48964738826)

On an EPYC 7763, the separate four-conversation study used a common 91.41-second kernel calibration and six fresh paired rounds. All 384 responses were correct. All 48 phases met the resource bounds. There were no rejects or transport timeouts. With reuse enabled, four active requests earned 43 of 48 warm credits versus 28 of 48 with two. Four had more credits in all six warm rounds. Fifteen requests became timely and none became late. The historical gateway also logged three cancellation increments across the full study despite complete client responses. There is no request-level timing for those increments. They remain unexplained. The mean difference was 2.5 per round with a 95% paired interval of [2.17, 2.83] in favor of four. Warm p95 queue time was 9.53 seconds versus 15.31 seconds, and p95 end-to-end time was 17.04 versus 20.37 seconds. Peak warm tree RSS was 5.15 GB versus 4.98 GB.

All request output hashes matched in this warm comparison. Reported hit counts agreed on 43 of 48 requests. Neither setting earned any cold credit. With reuse disabled, no task in either phase earned deadline credit. A difference between warm cache histories can explain part of a latency change. These data provide a reason to test a common history. They cannot establish a general default or a gain over Magnitude. The earlier two-conversation study ran on a different host.

### Common priming history

[Priming observations](../evidence/serving/primed.jsonl) · [Summary](../evidence/serving/primed-summary.json) · [Run](https://github.com/nazeeh111/Reflow/actions/runs/48971959608)

A new EPYC 7763 job used a four-conversation worker and a 91.34-second common calibration. Before each warm burst, it sent all eight tasks serially in the same order. Both settings completed all 48 priming tasks correctly and earned 30 credits each. The priming input counts, output hashes and reported cache hits matched across all six pairs.

Four active requests again earned more warm credits in all six rounds, **38/48 versus 27/48**. The mean difference was 1.83 per round, with a 95% paired interval of [1.33, 2.33] in favor of four. The p95 queue time fell from 16.01 to 8.23 seconds, and p95 end-to-end time fell from 20.01 to 16.85 seconds. Peak measured tree RSS rose from 4.98 to 5.11 GB. All 96 warm answers were correct, every output hash matched its pair, and every phase was resource-eligible. No arrival timed out or was rejected.

Four permits brought 13 additional requests within deadline and pushed two beyond it. Request 7 had a 12-second budget. Its times rose from 10.245 to 12.276 seconds in trial 1 and from 11.817 to 12.691 seconds in trial 3. Indexing starts at zero.

The warm hit counts agreed on 43 of 48 requests. On each of the five other requests, four permits reused five fewer tokens. Those five requests finished late in both configurations. Effective reuse can change during the burst even with common preparation. Retain all 48 pairs. The two jobs support a conditional gain in these warm bursts for the combination of admission and prompt reuse. They do not establish a general advantage for more concurrency, a change in the engine's batching policy or an improvement over stock Magnitude. A wider setting can cost more memory and perform worse elsewhere.

## Isolating a request latency difference

[Direct trial](https://github.com/nazeeh111/Reflow/actions/runs/48967599608) · [Raw data](../evidence/serving/provider.jsonl) · [Summary](../evidence/serving/provider-summary.json) · [One-line control](../research/build_control.py)

The first-delta difference in the agent trial did not establish a repeatable end-to-end task benefit. This experiment isolates one candidate cause. The stock CLI opens an OpenTelemetry provider using a synchronous span processor. Its endpoint was closed loopback with no collector. The control removes only the call opening the provider. The full Reflow overlay also disables that provider. The three programs used one source lock, compiler, profile and host. No trace service ran during the test.

On a four-vCPU Intel Xeon Platinum 8573C, twelve new standalone Responses tasks covered long-context text, JSON and tool requests. Every arm used identical 4B Q4_K_M weights, a 32,768-token context, one conversation, prefill of 256, greedy decoding and the same initial calibration files. Preparing that snapshot took 164.09 seconds. All six arm orders ran twice. Each trial launched a fresh worker and then repeated the same input warm. Cold budgets were 90 s from before worker launch. Warm budgets were 60 s. Memory and host limits matched the paired Codex study. There was one direct client with no application queue. A native queue duration was unavailable. First delta measures time from dispatch to the first text or tool-argument delta event. It excludes launch. An event can have an empty payload. These records cannot establish when text became visible. Whole task time includes launch in the cold phase.

| Worker | Phase | Credited | p50 first delta | p95 first delta | p95 whole task | Tokens/s¹ | Peak RSS | Worst p99 wake |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Magnitude | Cold | 12/12 | 44.89 s | 55.28 s | 77.49 s | 0.18 | 3.85 GB | 1.55 ms |
| Provider removed | Cold | 12/12 | 43.89 s | 54.43 s | 76.32 s | 0.19 | 3.85 GB | 1.65 ms |
| Reflow | Cold | 12/12 | 43.71 s | 54.69 s | 76.55 s | 0.18 | 3.85 GB | 1.44 ms |
| Magnitude | Warm | 12/12 | 1.054 s | 2.512 s | 6.39 s | 3.73 | 3.93 GB | 4.45 ms |
| Provider removed | Warm | 12/12 | 0.216 s | 1.647 s | 5.46 s | 4.55 | 3.93 GB | 11.21 ms |
| Reflow | Warm | 12/12 | 0.203 s | 1.656 s | 5.47 s | 4.57 | 3.93 GB | 5.28 ms |

¹ Nearest-rank p50 of generated tokens divided by phase time. The [summary](../evidence/serving/provider-summary.json) includes distributions of inter-event gaps, throughput and the complete paired differences.

**All 72 responses were correct and on time.** There were no rejections or invalid phases. Every matched pair agreed on request bytes, reported input tokens and cache counts, text and ordered parsed tool calls. The comparison excludes random call identifiers from output equality and checks their presence and uniqueness separately.

On the warm first delta, the one-line removal saved 575.65 ms on average against stock, with a paired 95% interval of [349.38, 796.31] ms. Nine of twelve pairs were faster. Full Reflow saved 576.20 ms [352.83, 795.05] against stock. Relative to the one-line control, the mean difference was 0.55 ms [−10.87, 11.71]. The one-line cold interval included zero. This result is specific to the closed local endpoint, CPU, model and workload. The credit interval for every comparison was [0, 0]. Do not attribute a throughput advantage to scheduling, assume the same timing on a configured collector or GPU, or infer a tuning payback.

### Repeat on a second CPU host

[Replication](https://github.com/nazeeh111/Reflow/actions/runs/48989876390) · [Raw data](../evidence/serving/provider-repeat.jsonl) · [Summary](../evidence/serving/provider-repeat-summary.json) · [Regrade both trials](../tests/test_provider.py)

The second run used four vCPUs on an AMD EPYC 9V74. It kept the schedule, budgets, compiler, pinned engine source, one-line change, model, context and launch settings fixed. A fresh build produced different executable hashes. None of the twelve new request bodies occurred in the first trial. Preparing its kernel files took 88.51 seconds. All 72 responses again earned credit, with zero rejects, no lost correct tasks and matching reported usage and outputs in all pairs. Compare within each host. Starting kernel snapshots matched within each run. Stock and the one-line control ended with their original digests. After each of the 24 Reflow launches the directory held one additional file with no net change in byte count. Post-run file identity therefore differs from stock. The observed hit counts matched.

| Worker | Phase | Credited | p50 first delta | p95 first delta | p95 whole task | Tokens/s¹ | Peak RSS | Worst p99 wake |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Magnitude | Cold | 12/12 | 33.23 s | 41.37 s | 58.78 s | 0.17 | 3.86 GB | 1.88 ms |
| Provider removed | Cold | 12/12 | 32.44 s | 40.97 s | 58.30 s | 0.17 | 3.86 GB | 1.93 ms |
| Reflow | Cold | 12/12 | 32.13 s | 41.34 s | 57.54 s | 0.18 | 3.86 GB | 1.63 ms |
| Magnitude | Warm | 12/12 | 0.965 s | 2.208 s | 5.07 s | 4.88 | 3.94 GB | 5.84 ms |
| Provider removed | Warm | 12/12 | 0.152 s | 1.244 s | 4.13 s | 5.76 | 3.94 GB | 8.86 ms |
| Reflow | Warm | 12/12 | 0.152 s | 1.244 s | 4.15 s | 5.85 | 3.94 GB | 3.65 ms |

¹ Same whole-phase definition as the first trial. The paired 95% intervals below resample the twelve task differences per phase.

The one-line change saved an average of 564.51 ms [340.19, 787.13] on the warm first delta and 435.61 ms [143.71, 699.46] cold. Eleven of twelve warm pairs were faster. Reflow saved 569.82 ms [344.09, 791.72] warm against stock. The additional 5.30 ms [0.48, 10.58] over just removing the provider did not repeat across both hosts. Every paired credit change was zero.

A post hoc split of the first trial motivated a check by task type before the second run. Each cell is the mean warm first-delta time saved by removing only the provider, across four pairs.

| Trial | Plain text | JSON schema | Tools |
| --- | ---: | ---: | ---: |
| First | −1.57 ms | 854.73 ms | 873.77 ms |
| Repeat | 0.63 ms | 833.81 ms | 859.10 ms |

Every JSON and tool pair benefited in both trials. The plain text effect was small and changed sign. This isolates a latency cost in the closed-endpoint configuration. Neither trial demonstrates more correct tasks by deadline. The release keeps the trace provider off for offline operation.


### Is switching off trace sampling enough?

In [two further CPU runs](sampling.md), default Magnitude earned 167 credits on 384 offers, unmodified Magnitude with sampling disabled earned 202, and Reflow earned 200. All three incorrect responses came from one scheduling mix with reuse disabled. The simple setting tied Reflow on all 96 warm arrivals with reuse enabled. The full comparison failed the quality and repeatability rules.
