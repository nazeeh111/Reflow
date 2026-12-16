# What blocked the first installation rehearsal?

[Build](https://github.com/nazeeh111/Reflow/actions/runs/49231661688) · [Rehearsal](https://github.com/nazeeh111/Reflow/actions/runs/49232036397) · [Observed installer checks](../evidence/qualification/rehearsal.json) · [Recount tests](../tests/test_package_calls.py)

Three packages built from [77db98b7](https://github.com/nazeeh111/Reflow/commit/77db98b7407182b5fec3b7bcaaf3d5dce38b1f4d) each passed 234 Python tests. The [Linux native compilation](https://github.com/nazeeh111/Reflow/actions/runs/49218896542/job/151415677145) also passed the patched worker's 122 scheduler and 109 serving tests. The installation jobs then used the actual packages with real weights. A release requires three complete mixed passes per route on each system.

| Job | Passed | Wrong | Not reached | Additional prefill and decode checks |
| --- | ---: | ---: | ---: | ---: |
| [Ubuntu](https://github.com/nazeeh111/Reflow/actions/runs/49232036397/job/151458129602) | 108 | 0 | 0 | 6/6 |
| [Windows](https://github.com/nazeeh111/Reflow/actions/runs/49232036397/job/151458129635) | 45 | 3 | 60 | 6/6 |
| [Apple Silicon](https://github.com/nazeeh111/Reflow/actions/runs/49232036397/job/151458129668) | 45 | 3 | 60 | 6/6 |

**198 of the planned 324 checks passed.** Windows and macOS each stopped after the first Magnitude round. The model returned only the first requested lookup on Chat Completions, Responses and Messages. In each failed round, text, JSON and the three independent cancellations passed. The six additional checks per platform observed partial prefill or active decode and matched subsequent output to a reference in another prompt-cache partition. They are a separate set of 18. The publication step was skipped.

## Memory at the Mac worker transition

The [standard Apple Silicon runner](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) has 7 GB of memory. The [earlier small-context tests](validation.md#mac-launch-uncertainty) could miss the behavior of the measured 4,096-token profile. Both 0.8B workers now require that context, one slot and a 256-token prefill. The hosted Mac test also uses a 384 MiB system reserve and two CPU threads on Magnitude. The product's extra 256 MiB uncertainty check remains active.

| Standalone package check | Available at Magnitude plan | Available near dispatch | First outcome |
| --- | ---: | ---: | --- |
| [Initial](https://github.com/nazeeh111/Reflow/actions/runs/49228506053/job/151446593590) | 3,671,949,312 B | Unknown | Application refused startup |
| [Wait for headroom](https://github.com/nazeeh111/Reflow/actions/runs/49230133096/job/151451886224) | 3,633,676,288 B | 3,544,317,952 B at first check | Timed out before launch |
| [Start promptly](https://github.com/nazeeh111/Reflow/actions/runs/49231193729/job/151455306807) | 3,700,637,696 B | 3,719,512,064 B | Started, missed second calls |
| [Rehearsal](https://github.com/nazeeh111/Reflow/actions/runs/49232036397/job/151458129668) | 3,613,966,336 B | 3,637,936,128 B | Started, missed second calls |

The threshold was 3,552,416,000 bytes including reserve and margin. The [standalone logs](../evidence/qualification/mac-startup.json) retain the first capacity refusals. The first worker's diagnostics were stale when the app refused its successor before launching it. The test now checks whether the log belongs to the current launch. All 60 readings over 120.65 seconds in the next run fell below the threshold. Waiting did not recover enough memory.

The installer test now keeps the plan close to startup, verifies the existing model inside the server and repeats the model listing and reversible profile checks after the worker stops. No admission threshold changed. These observations come from separate runner sessions. They do not isolate the effect of each file read or establish reliable capacity for other machines.

## Did cancelling a request cause the missing call?

The same omission already occurred **before the first interruption** on Mac and Windows. Giving each request a separate prompt-cache partition did not restore the missing call. Each of two general system instructions did. Linux returned both calls throughout. All 72 diagnostic streams completed, including those with the missing second lookup. This result weakens the cancellation hypothesis for this prompt. It cannot establish numerical equivalence of arbitrary cache states.

The [diagnostic](https://github.com/nazeeh111/Reflow/commit/14ea509f817e29608f718e5b977afa366541ba32) checked the installer digests against the original build. Each column contains one request per API before the six additional interruption checks and another after. The question, model, tool declaration and mandatory choice were unchanged. Each system-instruction variant used its own cache partition.

| Platform | Original request | Separate cache partition | Explicit order | Repeated use permitted |
| --- | ---: | ---: | ---: | ---: |
| [Ubuntu](https://github.com/nazeeh111/Reflow/actions/runs/49233019588/job/151461181607) | 6/6 | 6/6 | 6/6 | 6/6 |
| [Windows](https://github.com/nazeeh111/Reflow/actions/runs/49233019588/job/151461181667) | 0/6 | 0/6 | 6/6 | 6/6 |
| [Apple Silicon](https://github.com/nazeeh111/Reflow/actions/runs/49233019588/job/151461181327) | 0/6 | 0/6 | 6/6 | 6/6 |

[Raw observations](../evidence/qualification/probes.json) · [Prompt variants](../research/package_calls.py) · [Prospective comparison](../research/PLATFORM.md) · [Four installed panels](platform.md)

The first variant that restored the pair asked for all requested calls in the same response, in order. The other allowed repeated use of a function. Neither named a tool, a number, or an answer. These observations concern one familiar prompt in fixed order. The original mixed checks still failed on Windows and macOS. The two successful variants received no installer credit. The different results across builds do not identify a hardware or kernel cause. The [first candidate](platform.md) failed its decision rule. A separate [draw of new questions](repeat.md) qualified the second wording for a limited application test. A release still requires the original installation checks.

## A live desktop session on each original package

[All three test jobs](https://github.com/nazeeh111/Reflow/actions/runs/49244549994) used the original installers. The CLI checked capacity, verified the Qwen3 0.6B Q8_0 file and imported it under a second local name. The [desktop test](../tools/desktop_live.py) loaded the installed Python modules in a separate process, selected the import, set a 1,024-token context and one slot, then connected and disconnected a fresh Codex profile. It pressed Start server, Check APIs, Calibrate and Stop server, then reloaded the saved calibration. It checked the worker and model SHA-256 and session identity. Linux used a virtual display. The jobs had external network access.

| Actual UI controls | Mixed | Cancellations | Rejected | Calibration correct | Removed profile, stopped worker and read calibration |
| --- | ---: | ---: | ---: | ---: | --- |
| [Windows](https://github.com/nazeeh111/Reflow/actions/runs/49244549994/job/151499108964) | 12/12 | 3 | 0 | 0/3 | Yes |
| [Ubuntu](https://github.com/nazeeh111/Reflow/actions/runs/49244549994/job/151499109336) | 12/12 | 3 | 0 | 0/3 | Yes |
| [macOS](https://github.com/nazeeh111/Reflow/actions/runs/49244549994/job/151499109418) | 12/12 | 3 | 0 | 0/3 | Yes |

[Stored outcomes](../evidence/qualification/desktop.json) · [Recount](../tests/test_desktop_live.py)

For each system, the Responses route began six requests and completed five. Its cancellation deliberately stopped the other one. Every arithmetic prompt finished without a stream error. None returned the exact required integer alone. No median time for correct answers was available. The calibration result is a separate quality observation. A successful UI check cannot substitute for the original full-context installer suite or a real disconnected Codex task.

## Retesting the Windows and Ubuntu installers

While two Mac builds waited for a runner, a [separate check](https://github.com/nazeeh111/Reflow/actions/runs/49261625340) installed the two available x64 files from [build 49253353727](https://github.com/nazeeh111/Reflow/actions/runs/49253353727). Both earlier Mac attempts ended before a runner started. The third acquired an Apple Silicon host. This interim test checked the two x64 package hashes at download and again after use.

| CPU installer | Original mixed tests | Included cancellations | Additional interruptions with matched follow-up | Extra desktop checks | Exact calibration answers |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Windows](https://github.com/nazeeh111/Reflow/actions/runs/49261625340/job/151556793954) | 108/108 | 27 | 6/6 | 12/12 | 0/3 |
| [Ubuntu](https://github.com/nazeeh111/Reflow/actions/runs/49261625340/job/151556793407) | 108/108 | 27 | 6/6 | 12/12 | 0/3 |

Each desktop also cancelled three requests, undid its temporary agent profile and stopped the worker. The three arithmetic replies on each platform contained unexpected text. Only the verified Windows Magnitude worker used the [repeated-call instruction](repeat.md) here. This check excluded Apple Silicon and supplied no release attestation. [Installer observations](../evidence/qualification/x64.json) · [Recount](../tests/test_package_calls.py)

## Second full rehearsal

[Rehearsal 49264419157](https://github.com/nazeeh111/Reflow/actions/runs/49264419157) verified the [three-platform build](https://github.com/nazeeh111/Reflow/actions/runs/49253353727) at [6662d776](https://github.com/nazeeh111/Reflow/tree/6662d7769740a26568c75bf516b1b272b7215a70). The publication step was skipped. The 261 passes, three errors and 60 unreached checks comprise all 324 scheduled tests. All 18 additional prefill and decode interruptions passed.

| Installed system | Mixed passes | Errors | Unreached | Additional desktop checks |
| --- | ---: | ---: | ---: | --- |
| [Apple Silicon](https://github.com/nazeeh111/Reflow/actions/runs/49264419157/job/151567088308) | 108 | 0 | 0 | 12/12 |
| [Windows x64](https://github.com/nazeeh111/Reflow/actions/runs/49264419157/job/151567088145) | 108 | 0 | 0 | 12/12 |
| [Ubuntu x64](https://github.com/nazeeh111/Reflow/actions/runs/49264419157/job/151567088298) | 45 | 3 | 60 | Unreached |

The Mac and Windows checks now observed the repeated-call instruction enabled. The installed desktop on each passed three cancellations within its 12 checks, stopped the worker and undid setup. The imported 0.6B model again returned unexpected text for all three arithmetic questions on each system. Both 0.8B workers passed both calibration questions on each of these hosts.

The Ubuntu worker used the same binary as in the interim x64 check and the hint was off in both. It passed the first portable suite and all text, JSON and interruption checks in the first Magnitude round. It omitted the second call on all three APIs. The job stopped there. Neither observation establishes which CPU setting caused the difference. [Raw results](../evidence/qualification/rehearsal-two.json) · [Recount](../tests/test_package_calls.py) · [Linux follow-up design](../research/REPEAT_CALLS.md#independent-linux-application-check)

## Why did the 0.6B calibration show no time?

A [disconnected Ubuntu check](https://github.com/nazeeh111/Reflow/actions/runs/49269461756/job/151583668446) used the same Q8_0 file and llama.cpp executable as the installed Ubuntu desktop. It imported the local file under another name, started one CPU slot at 1,024 context, and repeated the 12 mixed checks including three interruptions before asking the three calibration questions. All completed. The worker returned unexpected text on every arithmetic question.

The [diagnostic](../research/arithmetic.py) asked each question again with three response formats, then drew 12 additional distinct single-digit addition problems. Each ordering of formats appeared twice among the new problems. The schema permitted any integer, with no answer supplied. The projected records keep lengths, digit groups and response hashes. The first three plain replies each had 43 characters. A number appearing within a longer answer did not earn credit.

| Output request | First three exact | New exact | Completed | Total request s |
| --- | ---: | ---: | ---: | ---: |
| Original integer only | 0/3 | 0/12 | 15 | 14.29 |
| Digits only with alternate wording | 0/3 | 0/12 | 15 | 4.63 |
| JSON object with integer field n | 3/3 | 12/12 | 15 | 11.70 |

This was one four-vCPU Xeon 6975P-C and one reused local session. There was no separate hardware replication or matched speed test. The strict text criterion stays unchanged. Calibration now reports an additional JSON measurement only for this Q8_0 model on the CPU llama.cpp worker when **every** text reply had unexpected formatting. A different integer, an incomplete stream or any exact answer keeps the original single pass. The additional phase uses the requested concurrency and number of rounds. The JSON median counts only strict integer answers with complete streams. The total wall time and attempt count include both formats. The application retains neither prompts nor replies in the calibration record.

[Recorded measurements](../evidence/serving/arithmetic.jsonl) · [Counts](../evidence/serving/arithmetic-summary.json) · [Checks](../tests/test_calibration.py)

## Windows partial stream timeout

The [Windows job](https://github.com/nazeeh111/Reflow/actions/runs/49421626662/job/152123273524) on [859dc08](https://github.com/nazeeh111/Reflow/commit/859dc08bb650f3d0fefe077ef7372000f845a7c8) had one failed assertion in 483 tests. The macOS and Linux jobs passed 483 each. This build produced no qualified release. A [readback of the original job](https://github.com/nazeeh111/Reflow/actions/runs/49424029589/job/152131582064) traced the failure to line 208 in the [original cutoff test](https://github.com/nazeeh111/Reflow/blob/859dc08bb650f3d0fefe077ef7372000f845a7c8/tests/test_sampling.py#L180-L211). The incomplete answer already got zero credit and the timeout status. Returning from the read took at least five seconds against an 800 ms observation limit.

On the Mac, suppressing the effect of cross-thread socket shutdown reproduced the long wait using a connected pair and the real HTTP parser. The silent peer took 6.015 s. A peer that sent a partial line in small fragments took 10.190 s. These local controls test a possible failure mechanism. The job log does not establish what happened inside the Windows network stack.

The [measurement client](../research/nvidia.py) now caps each underlying read by the remaining absolute time, retaining any shorter idle timeout. The same local controls took 0.831 s and 0.808 s. These one-off timings check the cutoff. Neither earns a serving credit. The [regression tests](../tests/test_sampling.py) include status lines, headers, chunk framing, incomplete streams and complete content-length and chunked responses. The original five-second bound and all earlier records remain unchanged.

The [targeted Windows rebuild](https://github.com/nazeeh111/Reflow/actions/runs/49431602789/job/152157895125) at [fe2aa26](https://github.com/nazeeh111/Reflow/commit/fe2aa269cd5826f4bd3e7d2c8a6525132f8c7317) passed the client suite, built and checked the package, and uploaded the Windows archive. This was a build check. Installation still requires a matched three-platform run. The same earlier candidate also had [two exact Codex file answers in three attempts and three late planner answers](project-check.md#repeat-on-the-installer-candidate). Those results stay with their original source.

## Three-platform rehearsal after the Linux instruction change

[Build 49462983634](https://github.com/nazeeh111/Reflow/actions/runs/49462983634) ran 497 tests on each system at [bc6fa0f](https://github.com/nazeeh111/Reflow/tree/bc6fa0f0e1e0f692557eb5bfb385b8acbed1b1cb). [Rehearsal 49465714156](https://github.com/nazeeh111/Reflow/actions/runs/49465714156) installed the same three files. The [reconstructed checks](../evidence/qualification/staged-checks.json) matched the staged CHECKS.json digest. This run stopped at staging. New installers require their own verification.

| Installed platform | API checks | Additional Magnitude interruptions | Desktop checks | Plain calibration | Structured calibration |
| --- | ---: | ---: | ---: | ---: | ---: |
| [macOS 15 arm64](https://github.com/nazeeh111/Reflow/actions/runs/49465714156/job/152274116711) | 108/108 | 6/6 | 12/12 | 0/3 | 3/3 |
| [Windows x64](https://github.com/nazeeh111/Reflow/actions/runs/49465714156/job/152274116700) | 108/108 | 6/6 | 12/12 | 0/3 | 3/3 |
| [Ubuntu 24.04 x64](https://github.com/nazeeh111/Reflow/actions/runs/49465714156/job/152274116676) | 108/108 | 6/6 | 12/12 | 0/3 | 3/3 |

For every installer the suite tested Qwen3 0.6B on llama.cpp and Qwen3.5 0.8B on both workers. Each combination had three rounds of four checks on each API with 4,096 context tokens, prefill 256 and one slot. Each round included one cancellation and a matching follow-up per API. Additional interruptions on Magnitude covered three partial prefills and three decodes. The Linux profile used the separate-call instruction. The other two used the repeated-call instruction.

The desktop imported the verified 0.6B file under a new name and used 1,024 context tokens. Each desktop cancelled three calls, reversed setup and stopped the worker. All nine plain arithmetic answers included unexpected text. The separate structured checks returned all nine exact values. These are fixed calibration questions. The result supplies no serving comparison.

[Desktop measurements](../evidence/qualification/staged-desktop.json) · [Recount](../tests/test_package_calls.py) · [Archived build checks](https://github.com/nazeeh111/Reflow/actions/runs/49463663584) · [Archived installation checks](https://github.com/nazeeh111/Reflow/actions/runs/49467805440)

## Did the installed launchers start?

The [entry rehearsal](https://github.com/nazeeh111/Reflow/actions/runs/49473365886) used the same three pinned installers from build 49462983634. The [test driver](https://github.com/nazeeh111/Reflow/tree/05cd5c34e3b21e1c4d794f46183316b117f048b2/tools) required the installed app to reach its first scheduled plan in a fresh profile. It separately ran the CLI server and the installed desktop modules with a licensed local 0.6B import. Each server completed 12 mixed checks, including three cancellations, and stopped. This was an additional test on a prior build. It supplied no release attestation.

| Job | Entry exercised | Network during these checks |
| --- | --- | --- |
| [Ubuntu](https://github.com/nazeeh111/Reflow/actions/runs/49473365886/job/152298955178) | The exact command read from the installed desktop entry, on Xvfb | Unprivileged process with loopback only |
| [Windows](https://github.com/nazeeh111/Reflow/actions/runs/49473365886/job/152298955108) | Installed Start menu command, visible Reflow window and fresh PowerShell path setup | Local import, external networking available |
| [macOS](https://github.com/nazeeh111/Reflow/actions/runs/49473365886/job/152298954716) | Application bundle executable named by Info.plist | Local import, external networking available |

The Linux job brought up only loopback in a new network namespace after fetching and importing the file. The macOS and Windows checks cannot independently establish network isolation. The Unix tests executed the commands that launch the desktop. Finder and Linux menu clicks were outside the test. The separate desktop driver exercised the controls, import identity, calibration, profile reversal and shutdown.

## What happened on 8abc6ef?

**The installers passed. The 4B model failed both agent reliability checks.** The [candidate](https://github.com/nazeeh111/Reflow/commit/8abc6efc63058e5849f6961e59151d1c9971939e) reached staging before a [README update](https://github.com/nazeeh111/Reflow/commit/4d972ca54a5f6173ec385ea513500952dba19e57) changed a packaged file. These are first attempts on that earlier source. Keep them separate from the actual release checks.

[Build](https://github.com/nazeeh111/Reflow/actions/runs/49522781359) · [Installation](https://github.com/nazeeh111/Reflow/actions/runs/49524889467) · [Reconstructed installation receipts](https://github.com/nazeeh111/Reflow/tree/0e5f4623905bb15e9894b5e14a4777c488f89e0c/evidence/reconciled) · [Agent records and receipts](https://github.com/nazeeh111/Reflow/tree/67d07c399ca7a903ace4c1ea60e356ad2e3a2cc7/evidence/reconciled)

Each native build passed 544 tests. The three systems installed packages with the same SHA-256 digests and per-file inventories as the builds. Each system passed three rounds on each of three worker and model routes. Across 324 checks, 81 verified cancellation and an unchanged follow-up. Separate controls covered nine interrupted prefills and nine interrupted decodes on Magnitude. Each installed CLI and desktop passed another 12 checks with a local 0.6B import. All nine plain calibration replies had unexpected text. All nine structured replies passed. Linux enforced loopback after preparation. The macOS and Windows local-file checks retained network access.

### Disconnected Codex outcomes

All four Linux jobs used only loopback, with the same Codex, Qwen3.5 4B Q4_K_M and worker digests. They ran the real CLI. The file tasks used three new inputs. All 36 protocol probes in these jobs passed, including nine cancellations. Only the first file task returned the exact answer with the required read evidence. The second reply contained the ticket but failed the exact check. The third command mentioned `counts.txt`. Its output contained neither required value. The three-consecutive-pass rule failed.

| File record | Four logical CPUs available | Successful commands | Completed Responses calls | Read verified | Correct | Seconds |
| --- | --- | ---: | ---: | --- | --- | ---: |
| [1](https://github.com/nazeeh111/Reflow/blob/67d07c399ca7a903ace4c1ea60e356ad2e3a2cc7/evidence/reconciled/job-152466743831.jsonl) | Xeon 6975P-C | 1 | 2 | Yes | Yes | 17.39 |
| [2](https://github.com/nazeeh111/Reflow/blob/67d07c399ca7a903ace4c1ea60e356ad2e3a2cc7/evidence/reconciled/job-152467792864.jsonl) | EPYC 7763 | 8 | 9 | Yes | No | 158.56 |
| [3](https://github.com/nazeeh111/Reflow/blob/67d07c399ca7a903ace4c1ea60e356ad2e3a2cc7/evidence/reconciled/job-152468139292.jsonl) | EPYC 9V74 | 1 | 2 | No | No | 44.05 |

In the [project job](https://github.com/nazeeh111/Reflow/blob/67d07c399ca7a903ace4c1ea60e356ad2e3a2cc7/evidence/reconciled/job-152468361844.jsonl), Codex ran the real memory planner on a read-only copy of 14 source files. The Xeon 6975P-C worker was ready in 182.64 seconds with one serving slot and 32,768 context tokens. The questions asked about the 0.8B model. All six Responses calls completed. Each command succeeded and returned the expected KV byte count. The third stripped reply had the SHA-256 of `0`. Two correct, timely answers failed the three-question requirement. The records cannot isolate the reason for the incorrect replies.

| Context | Requested slots | Planner KV bytes | Correct answer | Task / budget, s |
| ---: | ---: | ---: | --- | ---: |
| 4,770 | 1 | 59,768,832 | Yes | 27.95 / 90 |
| 6,281 | 2 | 157,286,400 | Yes | 27.29 / 60 |
| 3,217 | 4 | 163,577,856 | No | 19.59 / 60 |

### Mixed replay from a separate GitHub clone

The [first fixed-seed recording](../evidence/mac/preview-mixed.jsonl) used the [CPU probe](REPLAY.md#numerical-cpu-probe) with three integrity rounds. All 33 prediction records matched fresh processes in this Rosetta build. Each interrupted decode cleared seven positions and each partial prefill cleared two. Every subsequent start had zero stale hits. The [native Apple CPU study](native-arm.md) limits how far these results generalize.

Under heavy host load all ten arrivals missed their deadlines. Two answers were correct in each phase. The cold phase rejected one request and took 229.29 s. The warm phase rejected two and took 221.55 s. Rejections remain in the denominator. Neither a serving gain nor GPU behavior can be inferred from this replay.

```sh
python3 -m research.analyze evidence/mac/preview-mixed.jsonl
```

### Verifying another build

For a changed source revision, take the first three independent file jobs and one project job on that revision at the same settings. Keep all attempts and identify every tested SHA. Do not pool revisions or replace failures. A file reliability claim requires all three successes. A project pass requires all three credits. The installer checks exercise the 0.6B and 0.8B routes separately.
