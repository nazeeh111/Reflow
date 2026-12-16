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

## Release checks

An independent AI reviewer recommended holding the preview after reproducing four defects. The fixes now have regression tests. The reviewer also asked for the agent sample sizes and consecutive mixed checks to be explicit.

- Linux planning could miss a memory limit on a nested service. [The planner](../reflow/plan.py) now follows membership and mount information through visible ancestors. The reviewer's 2 GiB group with 1 GiB charged now refuses the workload.
- A second download could supply different installer bytes under the same build identifier. [The release verifier](../tools/release.py) now requires each installer's own tested digest, checks the tag before publication and verifies the public assets. [Negative tests](../tests/test_release.py) include a substituted file and a conflicting tag.
- [Responses validation](../reflow/protocols.py) could accept changed IDs and [the gateway observer](../reflow/events.py) could accept absent IDs. Both now require a nonblank matching string at the start and successful end.
- [Windows installation](../packaging/windows.py) previously ignored a modified nested file with the same name as the root manifest. [Upgrade and removal checks](../tests/test_windows.py) now preserve the tree and shortcut when they detect this change.

The [installed application results](validation.md#installed-applications) distinguish package verification from model correctness. A capacity refusal is unqualified. The two real agent samples cover different runs and remain separate.

## Later CPU trials

A further fresh-context reviewer regraded the responses and independently resampled paired rounds for the four-permit and primed trials, the first exporter control, arithmetic instruction test and fixed-revision Codex sample. The reviewer confirmed the reported totals and intervals. The [report](validation.md) now gives losses alongside gains, preserves three unexplained counter increments and includes the [filtered Mac test transcript](../evidence/mac/recheck-tests.txt). The first exporter trial suggested a task-type difference. The [second trial](validation.md#repeat-on-a-second-cpu-host) checks that split on new inputs.

The reviewer found that 36 passing stream checks coexisted with one failed disconnected agent task in three. That misses the reliability threshold. The added calculation instruction also lost one correct warm task. Neither became a default. Command counts alone cannot establish how a sum was computed. These reviews used the recorded evidence. They do not constitute a new physical replication.

## Replication and installation coverage

Another fresh-context reviewer regenerated the 24 standalone requests, confirmed unique inputs, regraded all 144 results and recomputed the 4,000-resample paired intervals. The reviewer also recounted the 27 installation suites at `1eaaeb83`. They found 297 of 324 checks passed, including all 81 cancellation checks. All 27 failed checks involved a missing second lookup. The reviewer used recorded measurements and code. They did not independently observe a running trace endpoint.

The report now defines the first text or tool-argument delta event, which can have an empty payload. It documents post-run kernel directory differences and corrects a rounded wake delay. The reviewer also found that the rehearsal's installer receipt alone could not establish which workers had completed. The [release verification](../tools/release.py) now links `CHECKS.json` to the same source, build, verification run and installer hashes. It preserves unqualified workers separately. Use this release-specific file when assessing the downloadable packages.

A separate independent review of the [repeated prompt study](validation.md#repeating-the-arithmetic-test) recomputed both studies from 16 distinct files and 64 attempts. It confirmed the cold regression, the uncertainty intervals and the count of seven later tool outputs with an exact sum. The original study did not collect that flag. The review checked receipt validation against incomplete and disallowed inputs. The [next installer rehearsal](validation.md#mac-launch-uncertainty) exercised the unqualified Mac path and retained every executed check.

## Simulation and candidate results

The first independent AI reviewer recommended holding the draw. The selected configurations could miss the allocator decision entirely. The [revised protocol](../research/SCENARIOS.md) added four fixed memory probes, crossed distinct cold and warm workloads, required byte-for-byte reconstruction before scoring, charged failed speculative work, identified interruption stages and enforced the polling bound during priming. These changes preceded the draw.

A fresh reviewer then regenerated the 32 workloads and independently regraded all 102,400 [simulated observations](../evidence/simulation/replays.jsonl). They reproduced the credit changes, uncertainty intervals and memory charges, including the loss of 72 valid completions when the large adaptive probe returned a slab. Their review covered the raw records and calibration arithmetic. The generated summary, external benchmark measurements and remote installer staging were outside that review.

The [results](simulation.md) correct a double rounding of batching throughput and distinguish the adaptive payback test from a separate fixed-policy calculation. The reviewer also reproduced the two CPU queue reconstructions, all three Mac numerical checks, ten late Mac arrivals, the candidate's two exact Codex answers in three attempts and the 27 missing second lookups across three installers. The findings support keeping the current scheduler. No reviewer measured Reflow on a GPU.

## Tool selection

An independent reviewer reconstructed all 864 wire digests from the seeds and regraded the two [worker jobs](tool-choice.md). They reproduced every summary field. Enumerating all 46,656 ordered resamples of the six paired rounds per cell confirmed the bootstrap endpoints. The shared two-call request reduces distinct first-pass prompts to eleven. Every observed loss was a stream that ended after the first correct lookup.

The reviewer demonstrated three ways a malformed stream could pass the old decoder. The [new checks](../tests/test_unambiguous_results.py) reject terminal item type changes, repeated JSON fields and duplicate stream endings. The older ledgers retained normalized calls. They cannot establish whether any of those wire errors occurred. The historical totals use the grader frozen for those jobs.

The [separate instruction study](../research/SELECTION.md) permits ties on larger controls. The original scorer incorrectly required positive effects on every model. The corrected version requires positive intervals on both 0.8B panels and checks the larger models for losses. It also compares automatic call arguments and checks for repeated bodies across panels.

## Ordered tool calls

A fresh reviewer reconstructed all 1,728 [instruction study](tool-instruction.md) offers and independently checked the two-call results against every ordered resample of six rounds. All 90 recovered answers had previously stopped after the correct first lookup. Automatic calls and both larger controls retained their scores.

The review found that the Mac installer always tested a smaller context where the new instruction rule was inactive. Both 0.8B workers now require three complete rounds at 4,096 tokens, one slot and 256 prefill tokens on every platform. An old capacity refusal remains in the historical report. The release validator rejects that outcome for new installers. The native build cache now includes the route fixture, verifier and request constructor.

The installed checks compare decoded answers before and after a stream interruption. The separate CPU replay compares prefill and decode interruptions with fresh processes. The installed Magnitude test also checks both phases using progress events and separate cache partitions. The portable API check observes a streamed decode interruption.

## Coding evidence and timing sensitivity

A fresh-context AI reviewer regenerated 48 distinct Python fixtures across [six jobs](code-tasks.md). They checked each ledger's digest, command evidence, execution counts, error and timeout totals and the timing rows. They independently confirmed that neither the worker comparison nor the added instructions and examples earned any original-deadline credit. The stored flags permit regrading. No transcripts are available for an independent reading of the actual replies.

The reviewer found that the recommendation helper could suggest an untested worker on the same weights. The normal CLI comparison selected the catalog route, but a custom worker directory could still inherit the suggestion. The [corrected comparison](../reflow/guidance.py) requires a matching engine, workload and historical evidence. The [tests](../tests/test_guidance.py) check the explicit portable route, custom worker settings and a supplied conflicting worker identity. A pre-download observation cannot verify the bytes of a future installation.

The same review checked the [timing sensitivity analysis](simulation.md#does-the-result-depend-on-the-timing-model), including the four inconsistent medians and all 120 combined or panel intervals from the supplied paired differences. The reviewer did not inspect the external measurements or the runners. The four timing variations reuse the original workload. No GPU qualification follows.

## Comparator and cancellation checks

A fresh-context reviewer checked the [CPU input comparison](../research/NVIDIA.md#what-a-cpu-could-verify), including the failed first check. They verified both job records against the supplied log excerpts and all ten upstream file hashes. Using the architecture and the pinned adapter in memory, they reproduced the same mapping digest for 320 text and 154 projector entries. Changing one input tensor name kept the counts and changed the digest. The source check does not cover kernel execution.

The reviewer found that a delayed launch allowed eight simultaneous requests with a client limit of four. The [new fixture](../tests/test_gpu_report.py) retains eight arrivals and caps active requests at four. A final device query timeout also used to drop both phases. A test now preserves all 16 offers and both correct answers while awarding zero credit. The grader checks raw memory samples, response status, event timing, usage and throughput. A terminal Chat chunk could be mistaken for an interruption. The [client](../tests/test_installed_check.py) and direct probes now refuse that boundary.

Earlier direct comparisons used a fresh reference but let the two interruption probes share a worker. The second follow-up could benefit from the first. New direct CPU and GPU comparisons start each interruption in its own worker. Installed Magnitude checks on one worker use distinct cache partitions and require a cancellation counter change. A client close alone cannot demonstrate when hardware storage becomes reusable. These changes leave the earlier raw outcomes and decision to withhold a performance claim intact.

## Installed tool requests and host timing

A separate fresh-context AI reviewer independently counted [the first four Mac and Windows panels](platform.md), checked the seed from the unstarted job and enumerated all 46,656 resamples per panel. They confirmed 255 credits from 720 planned offers. The second Windows interval included zero. The Mac host exceeded the wake limit even in idle controls. The first intervention remains unqualified.

Before the [second draw](../research/REPEAT_CALLS.md), the reviewer identified three ways a new comparison could mislead. An omitted call and an extra call can both be wrong while having very different consequences. A rejected baseline request could make the other condition appear better. The stated sample count could cover too little of the observed work. The [revised checks](../tests/test_repeat_calls.py) veto these cases, distinguish raw answers from timely credit and add separate unsalted requests with new names and ordinary wording. This was a review of the method and the earlier measurements. It made no decision about later results.

## Mac CPU replication and Linux tool results

A fresh-context AI reviewer reconstructed all sixteen mixes, 640 [Mac arrivals](fallback.md), 960 token and fingerprint comparisons and six interruption trials. The reviewer identified five lost deadlines on already incorrect JSON responses. The report now compares all five to their paired serial runs and distinguishes 155 timely completions from 96 credited completions. It also records the timing of the loaded-library checks relative to the draw.

For the [Linux two-turn check](tool-return.md) the reviewer confirmed the seeded values, first-request hashes, 72 distinct call ID hashes, recorded result bindings, counts and maximum exchange times. The review used the recorded outcomes. It could not reparse unretained response frames or reproduce numerical inference.

## Repeated tool calls on installed workers

A fresh-context AI reviewer reconstructed the 193 earlier exclusions, 1,248 request hashes, the 52 resource intervals, the paired estimates and the [joint decision](repeat.md). The reviewer also compared all 624 request pairs with the gateway change and bypass cases. The two systems shared a draw. Each had one remaining omission repeated across all three APIs. Only the Windows panels met the responsiveness threshold.

The reviewer found that the original grader could miss malformed or duplicate ID hashes when the answer was already wrong. Damaging the baseline alone could inflate an apparent improvement. [The correction](../research/platform_calls.py) checks every observed ID before eligibility, including partial replies. [Mutation tests](../tests/test_repeat_calls.py) cover both arms, transfer and damaged baselines. All 3,414 recorded calls from both instruction studies passed independent ID checks. The observations and estimates are unchanged.

The reviewer did not qualify the original installers. The [release check](../tools/release.py) now binds the Mac and Windows result to the measured Magnitude executable digest and checks the [live hint status](../tools/installed.py). Linux must report the hint disabled. Both portable paths must report the same separate worker. The three complete mixed rounds per route and the additional cancellation checks remain mandatory.

## Stock sampling as a control

Before the [additional CPU comparison](../research/SAMPLING.md), a fresh-context AI reviewer verified the three settings, the six order permutations and 18 historical draws. The reviewer found that an invalid token count could pass, a missing count could interrupt grading and a rejected request could appear to save time. The reviewer also reproduced impossible timing, mismatched executable and reference hashes between comparisons and a late end marker.

The [fixed scorer](../research/sampling.py) charges an invalid observation to its offer, requires matched executable maps and complete interruption references, and withholds timing differences on incomplete pairs. [Tests](../tests/test_sampling.py) include a blocked HTTP reader, a delayed end marker and 48 rapid rejections. The review used earlier observations and synthetic inputs. It did not measure a serving effect.

## Disconnected diagnosis and local planning

A fresh-context AI reviewer regenerated the earlier 48 module identities, the single pilot fixture and 16 new modules. The four published [pilot and paired summaries](extraction.md) matched the recorded evidence. No incorrect credit was identified. Only two gains occurred in pairs with identical original CLI reply hashes. No change to the default prompt follows. The first failed setup is now backed by [selected job lines](../evidence/qualification/codex-pilot-setup.json).

The reviewer demonstrated that a command mentioning the reproducer in a comment or using a longer filename could pass the original text check given matching output. The [new check](../research/code_tasks.py) requires the executable and argument list as a complete command. The original synthetic ledgers kept derived flags and output hashes. They cannot be rechecked at the argument level. The [paired grader](../research/diagnosis_pairs.py) now verifies elapsed time against launch and recorded call costs, checks for a nonempty source reply, verifies a tool-free final request and excludes trial failures. All retained scores stayed unchanged.

The reviewer also checked planner behavior for different, matching, missing and unreadable worker executables. A directory or dangling link at the expected executable path had been reported as a missing installation. The [fixed planner](../reflow/cli.py) withholds a candidate if the path is unusable or the binary differs. Before worker installation the CLI explicitly labels historical advice. These checks evaluate selection logic. They do not measure recommendation accuracy on a new machine.

## Sampling control and disconnected planner results

A fresh AI reviewer regenerated 192 request hashes from 12 seeds, checked the 72 launches, all 216 resource windows and 36 interruption controls, and rescored all 1,152 arrivals. The 167, 202 and 200 credits and all three errors in the [sampling report](sampling.md) agreed. Exact enumeration of the 46,656 resamples per cell confirmed the credit intervals. For B warm with reuse, the exact interval for additional Reflow time was 329.37 to 605.53 ms, close to the predeclared sampled interval of 328.95 to 598.86 ms. The three [planner results](project-check.md) and six local Responses completions also agreed.

The reviewer exposed a false pass in a synthetic comparison with the same substitute executable hashes and empty memory observations. The collection and grading steps now bind both worker hashes. Credit requires the observed single capacity and place and consistent memory classifications. A correct but late or over-budget planner task previously lowered the report grade without failing the live workflow. It now fails the workflow. An independent comparison checked all 14 Python source hashes against the recorded Git tree. Replay binds that full manifest and rejects a shortened one. Six-run rate summaries specify nearest-rank p50. The original measurements are unchanged.

Review packet `652a40c174bbd4af769f6c18f9734ca0db84e11996480ee82d60977ae9fb08d8` and verified revision `57f0394edc52095190d02c50c4a7cf206de75f8c24511a067ecd84cf7d439ded`. The packet held the public task projection. The reviewer could check five of the source files directly and could not independently observe operating-system calls or inspect a private agent transcript.

## Linux desktop release decision

A separate reader reproduced all 624 observed Linux calls, including the three omissions in the same paired round. Neither panel met the rule for a default instruction change. The reviewer also noted that each diagnostic sent 312 requests before the original check. Those passes cannot resolve the [installation failure](qualification.md#second-full-rehearsal). The planner now warns about intermittent missing calls. The [additional host protocol](linux-calls.md#fresh-installation-before-the-next-diagnostic) fixes the number of hosts and uses the unchanged installer order first. The two earlier cases remain regression inputs. The release gate is unchanged.

Review packet `1755391f8bdd115ffe4aa184e67e80272afa97de6c0440d1e245abb115af8525` and checked revision `ffc15f76273a15e3c317f858ac9623fc813eb295ed252847bdb5e61626677597`.

## CPU prefill comparison before collecting results

A fresh AI reader reconstructed the [162 arithmetic responses](variance.md), the preparation order and all 46,656 resamples for a six-round contrast. The shortest prompt time for the isolated target was 12.533 seconds, already over its 12-second budget. This supports testing the [prefill setting](../research/PREFILL.md).

The reader demonstrated that a response finishing before its own recorded progress could score, as could contradictory output, prompt or cache counts. The grader now checks those values and the client clock against native timings. All 1,314 previous sampling and diagnostic rows reconciled. A failed launch without timer samples now keeps all 16 offers at zero credit. The interruption checks stop at the first failure and the two jobs must share one reference signature for selection. The reader checked methods and existing data before the new jobs were launched.

Review packet `a158ead2b10810757a192301f0c8a65f040c1423ba90f5cc5608ff0f786ab662` and verified revision `14b8ac90f0164c854cf2be3c3791ac1700e2c76ef370b08bc634fa0d57121066`.

## CPU profile and native Messages diagnostics

A fresh AI reviewer replayed the first three completed [startup ledgers](startup-hosts.md), both earlier Linux panels and four synthetic draws for the [six-host protocol](../research/HOST_CALLS.md). Each draw respected all 401 prior exclusions. The fourth startup record became available later and is included with the other outcomes.

The reader reproduced false passes with a duplicated service session, impossible timer coverage and three different control failures. Each now blocks eligibility. The grader checks six distinct sessions against the original job records, uses observed percentile ranks to bound timer coverage and requires valid control measurements and no losses. A control host cannot qualify on its own. The direct Messages check now uses the gateway's native path and version header. These are pre-dispatch corrections. The original 192 HTTP 404 outcomes are retained.

Review packet `7e873e322f2e8de0d2633d9e6cc7f23569189fd29f253d42ba6534d6364374e5` and checked revision `0bf42f41824c4b78bddd6314a9fd005cae7de55ae9979aa07fe2e6974fbd2c43`.

## One-permit queue comparison before dispatch

A fresh AI reviewer regraded all 96 [serial observations](../research/BACKLOG.md) and enumerated the 5,040 possible pending orders per burst. The maximum mismatch between inferred and recorded starts was 2.608 ms. The reviewer also demonstrated a false gain from 20 ms of arrival skew when no request had actually bypassed another, and a response that would have finished before its native work could have completed.

The revised study requires actual changes in grant order and a separate paired effect after accounting for arrival differences. It checks native times from the permit grant. A cache miss can use the byte-matched Ubuntu worker in the verified DEB. A separate test checks the exact positions of the bypasses and cancellation at handoff. These checks precede any new measurements.

Review packet `ab78a710f57d999eb02f681ea438e4c9387bbbab881d3a6ab0d21f30563fdeae` and verified revision `6fded7995063519f3b980dacda36f03ce000eb47f1725951fc712e4f70b03505`.

## Device accounting before hardware qualification

A fresh AI reviewer examined [the prospective NVIDIA matrix](../research/NVIDIA.md) and reproduced a false break-even count of 297 on an impossible synthetic timeline. The old grader accepted a shorter replay than its closing observations. Other findings included retained credit after a template mismatch, uncharged initial monitoring, invalid interruption counts, and a long study that could exhaust redraw attempts despite unused inputs.

[The corrected harness](../research/nvidia.py) charges both full observation intervals and initial monitoring. A template mismatch preserves the offers, earns zero credit and stops the experiment. The grader checks all clocks and the bounded integer evidence. A new test exhausts each input family without replacement. Slot changes also change graph capture sizes and are labeled accordingly. These are offline checks on software, with no device observation or automatic approval.

Review packet `dab5be17d4aa466af62f365cf3d358d6ba92d1d89d86572a22b09f1c2ce3bf57` and checked revision `85725edf2c0d86e6ca92e7a05fd9d8b0525ee8139ad80aee3650fcf47f82d2cd`.

## Prefill measurements and follow-up controls

A fresh AI reviewer reproduced the two [CPU prefill comparisons](prefill.md) from the original records. The review covered 96 prompt hashes, 72 interruption checks and 1,152 observations. It confirmed a lost correct answer and a lost timely answer on stock. Neither 128 nor 512 qualified. The review used saved records and fault injection. It could not observe actual batching.

Before the [next trial](../research/PREFILL.md#one-wave-per-step), the reviewer demonstrated that impossible monitor counts, a blank call ID and Boolean token counts could pass a positive fixture. The replay now rejects those cases, counts the gaps between RSS samples, and bounds completed wakeups. A failed initial integrity check leaves an explicit plan for all six draws, 36 launches and 576 unstarted requests. A test verifies that no draw takes place and no latency is assigned.

Review packet `46aeed32f8c20070eb4afcab974101ccd4e501a4c29d5761ad389c51ffbfe321` and checked revision `e344b04cb3f03792b397681cae71adbb1e55e37a9f8879d08f15c94427cd5f92`.

The [first two wave launches](prefill.md#preparation-failures-before-the-1024-comparison) failed during setup. The corrected inputs and tests are recorded in child packet `a77bd45dccf70f03a23bdc7649490cb7dc2a96173a582d7e6614a63df3407dec`. This follow-up was checked by the lead. The observed outcomes of both setup failures are recorded separately.

## Six Ubuntu installations

A fresh AI reviewer matched all [six Linux summaries](host-calls.md) and regenerated 2,736 request hashes. The reader reproduced all 78 monitoring rounds and all 108 interruption outcomes across the three launches per host. Each 9V45 panel recovered 21 correct answers and missed 33 of 36 one-digit pairs. Only the two 9V45 assignments met the predeclared target rule. The Ubuntu installation check remains failed.

The reader could swap two job numbers, change an installed weight hash or remove pass and interruption evidence without changing the original decision. Replay now checks all six independent job receipts and reconstructs each actual attempted round through the original stopping point. The negative tests reject each alteration. The recorded inputs still yield the same decision.

Review packet `c9b094bd365aedcf9bdad0b791b9e6c254728b925d78bca27f1257d20e8c5e73` and verified revision `62067d2c417087eef41a24e58a8a2452ebeb9b46b1438001f2dc1809d1f4f3fa`.

## Comparing three instruction variants on Linux

The fresh AI reviewer reproduced both [development pilots](../research/HOST_CALLS.md#pilot-readback). Each host scored 24, 33, 48 and 48 correct answers in the four conditions. A position-only failure could select the proposed instruction in a synthetic test. The revised test assigns every order equally within each API and task family. Repeating the same fault now gives all three instructions 68 of 72, and none qualifies.

The reviewer also found an uncharged delay between serial requests and an impossible sequence of host readings. The updated collector measures from the prior completion, records dispatch and checks the elapsed clock against the sum and ranked bounds on wake delays. The comparison requires receipts for two original first attempts. A lost action, a change in a failure against either control, or an identical wrong argument can block the change. Call IDs must be unique within each reply. These are independent one-turn exchanges.

Review packet `631c2ceb308129fd5c22e0fd23850c66e1d137599f3775615c79e079c9108e75` and verified revision `35066ac05a01eb9c0b357e7ee45cdc64de9081256d1437c7ec64611018e7860d`.

## Six reconciled CPU jobs

A fresh AI reviewer reconstructed the [576 queue arrivals](backlog.md), [1,044 tool attempts](hint-check.md) and [two failed 1,024-token starts](prefill.md#what-stopped-the-larger-launch). The reader reproduced both original prefill summaries and checked the precise CPU, Metal and CUDA launch limits against the pinned engine. The verifier compared the archived files against their receipts. The [separate GitHub check](https://github.com/nazeeh111/Reflow/actions/runs/49390630649/job/152013560871) matched the original archives and the console records.

The review identified a misleading description of the second queue job. FIFO and the candidate tied there. The two changes coincided with reversed arrivals. The instruction study tested new one-digit pairs on a different function. Its gains over the earlier hint came from just one question per host. Neither study supports a default change. The planner now refuses unsupported prefill sizes before downloading.

Review packet `8699eaac09e32bbd6d4a8024a2d8626d774a19f6979e573d17f3f2c7f68e9b3a` and checked revision `ff509ca7359fb2ba7f57764a6997f60ff0d9d29db44c2ae53e1c9e8749bf4747`.

## Last one-digit argument pairs

A fresh AI reviewer checked the [proposed Linux follow-up](../research/HOST_CALLS.md#follow-up-on-zero-and-duplicate-arguments) before dispatch. The reconstructed test covered all 28 pairs. Replacing line endings in a fixture exposed a gap. A grader that rebuilt sorted JSON could accept different file bytes. A later job could also have attempt number one. The new comparison now requires original line bytes, the recorded run IDs and the two reconciled archive receipts. The separate workflow checks every live assignment at that revision. Fixtures cover extra dispatches, changed bytes and missing receipts.

The primary score combines two families. A gain on one function may drive the total even if all three variants answer every question on the other correctly. Separate counts and a mandatory perfect digit-pair check preserve this distinction.

Review packet `09f8a56365d22af6c46cc2d29ccf4f8169c936a9c7e8edb03b1deabd405a9e02` and checked revision `52f133531510c10c873fbbebfdddfab00e3d3f8c87598a86f3f0b77990f99009`.

## Native Apple CPU panels

A fresh AI reader reconstructed the 1,429 candidate draws, 376 timely successes in 640 attempts, all 960 numerical comparisons and every table row in [the native report](native-arm.md). Comparing different builds uncovered a greedy-token change on the surviving request. The report now distinguishes within-build interruption agreement from a changed prediction across CPU settings. It also identifies nearest-rank rates, decoded text, the round number and the alternating policy order. The checks support keeping the current scheduling and fallback defaults.

Review packet `56a75ff8457c4885030f66ed3619595d0f54d4ba24bead66eae9d6053d861336` and checked revision `4ace99b31718bd8823d2bd665cb1abbdb0718e3c068354013f5fcb1369f41bfd`.

## Intermediate prefill comparison

Before any new dispatch, a fresh AI reviewer reconstructed the earlier prompt lengths, timing limits and 54 exclusions. A contradictory fixture could report visible text before generation and still qualify. The new reader rejects it. It now cross-checks the original assignments against the embedded run IDs, retains calibration inventory failures and rejects inconsistent final kernel digests. The [protocol](../research/PREFILL.md#intermediate-cpu-step-after-the-launch-limit) now separates the four task families and records periodic prefill counts. Periodic updates leave exact launch counts unknown.

Review packet `ee04200b8b04c985c521ea2ae93a3da8a73b1e856d8beaf9c34bb42e40c1d61c` and checked revision `ea3b64133c498e7c6379d1516eca9129261bc197f1b7f7fb8b109292689428d0`.

## Page occupancy and real allocator checks

A fresh AI reviewer reconstructed ownership independently from original request, queue and completion times. The reader reproduced all 184 affected phases and the unchanged maxima in all 100 groups. The same reader exercised the pinned vLLM classes in memory on all 512 histories and reconstructed the 111 graph sequences. The original [CPU workflow](https://github.com/nazeeh111/Reflow/actions/runs/49404218708) compiled and ran the Rust tests and the installed CPU wheel. The reviewer checked the reconstructed numerical record against the receipt without retrieving the hosted ZIP or binary.

The reader showed that reversing eviction priority would still pass the original partial eviction control. The new fixture requires both uncached pages to be reused before evicting the idle prefix. This validates an additional block policy check. Physical device memory and serving results remain unmeasured by these checks.

Review packet `88d98793ab74d4589902f6c09122f9981cbe46caf2dc4eddf73e290a84e477dd` and checked revision `fa6b7d914a6b256d9ffc88856aff4851c4c431d05b4ebf4167539cf02a7ee6a4`.

## Fresh Linux tool requests

A fresh AI reviewer independently recounted the [1,080 responses](guidance.md), all 28 digit pairs, all 12 interruption checks and both interval calculations. The reviewer matched 1,008 request hashes and did not independently regenerate the 72 transfer hashes or 817 historical exclusions. Both jobs supported a new installation test on the specific Linux profile. The review does not certify an installer.

The reviewer found that a correctly formatted but different ZIP hash could pass the offline check. I repeated the [original hosted check](https://github.com/nazeeh111/Reflow/actions/runs/49410365295) on the [same archives](https://github.com/nazeeh111/Reflow/actions/runs/49413875978). The Git trees matched. Both offline readers now pin the entire original receipt, including archive length and SHA-256. Tests substitute different plausible digests, sizes and IDs. The reviewer saw only the public evidence in the packet. Neither the reviewer nor the local machine retrieved the compressed files.

Review packet `f7b097bd4477de9fab169bc3dd23d6b5104d6e495675b7918a89c78399cc691e` and checked revision `193994e30707c4099b6044eef7517586163113afa21b6bc82b06b2cab7a2e4ad`.

## Results at the 384-token prefill step

A different fresh AI reviewer regraded all 1,152 answers, 72 interruption comparisons and the resampled intervals. The reader confirmed the [negative decision](intermediate.md), including all nine losses of credit from 256 to 384 despite unchanged paired output on those nine requests. The reviewer found missing task-family detail across workers. A separate [replay](../research/prefill_families.py) now reconciles the gains and losses within each job, phase and task family against the original comparisons. The note also distinguishes scheduled arrival from actual dispatch and cache behavior during timed and interruption trials.

Review packet `a4eb6399edde129388187dfcd448014f3679e4f3a7640a7ca4431e7ddf413633` and checked revision `59fe3ee42f68198d78c6d6f3f8828e8fe4022b92f149be4ff092e0f44f1f37dd`.

## First and repeated Apple tool replies

A fresh AI reviewer reconstructed [the paired handler result](native-api.md) across 36 questions and 72 processes, including the two lost opportunities, both intervals and all nine omissions. The repeated request concealed a first-answer regression. The reviewer accepted keeping the default. Counts in the original record were complete.

The reader identified two limitations in future runs. A recording failure could lose a finished first response, and the decision flag could omit the separate mixed guard. I injected a broken second stream and a shutdown timeout, preserved the first reply and its clock, and required the matching 36-check guard before any favorable flag. The original summary still regenerates byte for byte. The reviewer could count all 27 mixed cancellation triplets but had no access to the original worker logs or the earlier exclusion ledgers.

Review packet `d16b473a332de425c8063dbfaee760ba1eb2cd0f2c5a6e272629e41c2d672857` and checked revision `e014765cb583819cf683838278972f219d6230086d1f5f15a20d9a7bc6a4d30c`.

## Paired Codex planner design

A fresh AI reviewer checked [the design](../research/AGENT_STEPS.md), source manifest, workflow and synthetic fixtures before dispatch. The original first-task clock skipped work between readiness and profile setup. A hypothetical response lasting 89 seconds could earn credit after two additional seconds of setup. The [revised clock](../research/agent_steps.py) starts at the first authenticated model response. The [regression test](../tests/test_agent_steps.py) counts 91 seconds and withholds the credit.

The reviewer also showed that the reader could accept more timer delay than elapsed time, accept different kernel inventories across jobs and report a positive task rate after every submission failed. The new checks bound summed delay by observed ranks, require the same initial inventory across both jobs, and distinguish offered, completed and credited rates. The two jobs can recover the pinned worker from the verified package on a cache miss. A failed original job still counts. This review concerned design and execution conditions. It preceded model execution.

Review packet `87a6b39fede2fc4fddbb148193a11fd132e8e9bb01f9f76f2321e9e706d54002` and checked revision `f92842db25b5152e45ded40d413cb8e8fdc661dbd13f1d33ca72369e34aa52f4`.

## Three installed packages

A fresh AI reader independently checked build and installer hashes, the staged check report and source identifier, and the original 324 API passes, 18 additional interruption pairs, 36 desktop checks and calibration outcomes. The reader distinguished the [verified staging run](qualification.md#three-platform-rehearsal-after-the-linux-instruction-change) from publication. Every new release still requires its own matching checks.

The first UI driver selected its interpreter directly. The follow-up exercised the actual [installed launch commands](qualification.md#did-the-installed-launchers-start), a new Windows PowerShell session and an additional CLI replay on each system. The Ubuntu process ran in a loopback-only namespace. Windows and macOS used local files without a network block. The package verifier now checks the complete install tree against the expected sources and wrappers and emits a digest of the file inventory.

Review packet `eef28fcabfbbb7179ade4e4b8a32d80e8c1e7de9302f399e79f9139846b9cc74` and checked revision `f47e7c46224796fd4bbc78f2bd2211013e918e7a93e014c14b2168ba487fd809`.

## Disconnected planner outcomes

A fresh AI reviewer independently reproduced the [72 application outcomes](planner-steps.md), initial draws, pairing, timers, controls and both interval calculations. The only extra timely answer on panel B reflected a different final answer. Both commands finished within the deadline. The review identified a rounding error and an ambiguous use of median. Rates now round directly from stored precision and p50 denotes nearest rank.

The reviewer also found missing evidence for decoding and dispatch timing. The [source trace and timestamps](planner-steps.md#what-the-decoding-check-found) show that the client omitted the sampling options and the pinned engine defaults to sampling. Both dispatch numbers were preserved before grading, with the limitations of local timestamps stated. The result remains a record of ordinary application behavior. It fails the requested greedy condition and does not support changing prefill or claiming a serving gain.

Review packet `40b2d7839d6a55c4b4947141c0d1dc5ccba132b245a0e2d3987b415a23030e69` and checked revision `77622d09186fdb7a090f27724bfd6d93cab36b6f8b629262402e8f8b13b38ebb`.

## Controlled decoding and live-slot checks

Two fresh AI reviews used independent, fixed copies of the requirements, source and evidence. Neither represents a human audit.

- Before the [explicit decoding study](../research/GREEDY.md), the reviewer found an accidental dependency on a second executable after a cache miss, missing start-failure accounting and a case where serial calls exceeded their task window. The [repair and tests](../tests/test_greedy.py) exercise the single-worker path, retain the successful sibling when one job has no ledger and reject two 50-second worker intervals inside 89 seconds. The diagnostic records which settings were present at ingress and preserves live tool history in the requests. The study has no effect on installed clients.
- The [native handler recount](native-api.md#can-a-cancelled-slot-be-reused-while-another-request-is-live) confirmed nine logical slot reuses, 36 correct replies and three credits. The reviewer identified delayed survivor reads, a separate host reserve and a faster repeat that lost credit on timer coverage. We checked all three against the recording and source. The startup error now links to [selected traceback locations](../evidence/mac/native/live-slots-startup-frames.json). The observed matches cannot establish numerical equivalence or physical memory release.

| Review | Initial packet | Resolved packet |
| --- | --- | --- |
| Planner design | `6cb0c179773792cf273cf8819a2c027c16b3f280a14eeb22104ba7ec85cdfd4e` | `6e80d81d3b7ca1471f79c63e41498bf5f61b81e119e62bca57f722ec79603fab` |
| Apple slot and reuse records | `9838319d42e17388cc8022da6dd1f9f5726ed5a1644894734ece09b6c613ab07` | `2a7420d1d249fa2cc6b579287f32a0779d166293af81cc95f9a7b4570c38a438` |

## Recorded planner results with explicit decoding

A fresh AI review of the [two registered runs](planner-greedy.md) independently reconstructed the question draw, job identities, 72 task outcomes and 144 Responses observations. The reviewer confirmed the primary score and found that all five extra credits had a one-token difference in the second input. A separate check charged time between submissions to the preceding task. That convention reduces the five gains to four and moves the exhaustive lower bound to zero. The recorded decision and 256-token default remain unchanged.

The [additional checks](../tests/test_planner_study.py) reproduce the differences and the clock sensitivity. The review used the public observations and source. It had no private transcripts, per-token logits, competitor measurements or GPU results.

| Review | Initial packet | Resolved packet |
| --- | --- | --- |
| Explicit decoding results | `c7620ead749ba0ce25deb214d366b1cb7894e92437a6c8d0d2bbc79eeb08b4b5` | `2eac5e1c17c8f232e77f536d16801c92b53354ef811c2c337455894435ed1348` |

## Matching both planner turns and checking post-cancellation predictions

Two independent AI reviewers examined separate fixed packets.

- The [planner design](../research/MATCHED_TURN.md) reviewer found that contradictory component hashes could pass the original decision check. The [revised tests](../tests/test_matched_turn.py) require agreement on both requests, tools, command arguments, projected results and token counts, plus 18 distinct tasks. A [real client preflight](../evidence/qualification/codex-wire.json) exercised two commands in the isolated environment with a scripted worker. It checked the request format only.
- The [Apple CPU review](native-arm.md) distinguished 12 predictions before the intervention from 21 afterward, including three predictions on a surviving sequence. All 33 matched normal completion in the same batch arrangement. All six isolated split and whole prompt comparisons differed numerically even without a prior cancellation. The [independent clock check](../tests/test_slot_math.py) now includes readiness and processing time. These results support keeping the fallback and assigning no physical memory credit.

| Review | Initial packet | Resolved packet |
| --- | --- | --- |
| Two-turn design | `9cb431c87e108f2f9cc85c875a1a811b26fd3451a15bd3e677d69317d293dba8` | `3d1a2af5836e9a1ded78155a3729ab851fb6d5bdf7b70fb7ac7dd4429b47c135` |
| Apple CPU predictions | `89dab765e8a8b78a021c91cce5d75d5cac5fec9d40c7bf4b7cb627aa26e96ccf` | `c3dde9e5fadc93ffad8f97e9ef4d6c92badd4466e990017a69aef4754b97d5cb` |

## A mixed workload under host contention

An independent AI reviewer reconstructed the [Mac replay](heldout-mix.md), including the 38 exclusions, 11 prediction checks and ten late offers. The reviewer identified prior examples of all five prompts and the analyzer's treatment of an explicit seed. We [verified](../tests/test_heldout_mix.py) the earlier records for both phases. The new combination produced seven completions. Each repeated an earlier response, including the three wrong ones. Three other requests expired in the queue. This diagnostic has one policy and no independent timestamp for the draw.

Review packet `1c171211457dced1c07887a19844b93fcb8ffcac092a4abf5ace692eb911f1eb` and checked revision `4884020127ece446b2c2a26f89147ea5fc28e325a2f7616f965ad6144ef1c410`.

## Paired requests on both Codex turns

A fresh AI reviewer reconstructed the [two-turn study](planner-matched.md), including both file digests, dispatch seed, 18 questions, 24 interruptions, 72 answers and four timing intervals. The two settings tied on deadline credit on both jobs. Different kernel inventories also prevented qualification.

The reviewer found that every warm first-call cache hit came on the third question in a launch. We [checked](../tests/test_planner_study.py) all such positions in both jobs. The task always asked about four slots. Its position and preceding inputs prevent attributing the timing difference to cache reuse alone. We also verified the clock and memory boundaries against the source. The report now includes request parsing in the queue clock, inventory hashing in total wall time and the controller, client and tools in peak RSS. No model or scheduler change followed.

Review packet `ed666bdbeb2123f7e4feb05a40c79c984fa6112307b8abefb76b5c9a44df1ba6` and checked revision `6108f6f656d9c792ace5fa15a2ce58050e17a6ba7b21363d5de681f36e578da5`.

## Agent checks for the staged 8abc6ef packages

A separate AI reviewer matched all four [first-attempt records](qualification.md#what-happened-on-8abc6ef) with their job receipts. The reviewer reproduced the planner questions, command and reply digests and the two failed reliability criteria. The review covered seven of the fourteen source modules. A separate Git tree comparison checked all fourteen. The reviewer flagged fixture output in the agent logs. The installer digest checks use the native build and actual installation receipts. We kept the three missed agent answers in the release history.

Review packet `e7abed5bc1cb91ff0c1d16918a36af95c30167d439f0105ff6c665d8c8583932` and checked revision `96bf4e22806a81538d32bbfb528553e273d042ef625ee9186fcba3c36b8130ae`.
