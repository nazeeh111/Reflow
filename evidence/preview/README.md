# Reflow 0.1.0 verification

[Preview downloads](https://github.com/nazeeh111/Reflow/releases/tag/v0.1.0) · [Tested source](https://github.com/nazeeh111/Reflow/commit/55a51542f4322389948d91d565a8b9888f413af9) · [Native builds](https://github.com/nazeeh111/Reflow/actions/runs/49765854240) · [Installed checks](https://github.com/nazeeh111/Reflow/actions/runs/49800536061) · [Agent results](https://github.com/nazeeh111/Reflow/tree/0aa42da19a643823b71076ec7912d80e32ccf429/evidence/reconciled)

**All three installers passed their API checks. The separate Mac CPU replay missed all ten deadlines.** Both outcomes belong to the [released revision](https://github.com/nazeeh111/Reflow/tree/55a51542f4322389948d91d565a8b9888f413af9). This branch adds evidence and offline checks. The tag and packages are unchanged.

## Check a download

Save the [verifier](verify_preview.py) from this evidence commit. With Python 3.11 or newer, pass the original installer filename, or pass the directory containing all seven release files. The verifier reads the local files, compares their SHA-256 hashes and checks the installation record when all seven are present. It has no network or installation step. A matching hash identifies these bytes. These unsigned builds carry no publisher signature.

```sh
python3 -I verify_preview.py /path/to/Reflow-0.1.0-native-macos.pkg
python3 -I verify_preview.py /path/to/downloads
```

The [hosted inventory summaries](inventory.json) matched the [summaries from a separate extraction](downloaded-payloads.json) from the public downloads. The regular file counts were 112 for Ubuntu, 111 for macOS and 114 for Windows. Each summary gives one aggregate digest per platform. The [full list](files.json) gives each regular file’s relative path and SHA-256. The [inventory code](../../packaging/verify.py#L33-L84) hashes the sorted mapping to produce the aggregate digest. Check the complete installer separately with the verifier. [Build receipts](https://github.com/nazeeh111/Reflow/tree/0d9d016f3f381597f7eede00aefa7c9d87583435/evidence/reconciled) and [installation receipts](https://github.com/nazeeh111/Reflow/tree/eaf1d5dbb8748d6fa4463484883edbf807f2329d/evidence/reconciled) record the hosted observations.

The [installation record](CHECKS.json) covers 324 passing checks, including 81 stream interruptions with a matching follow-up. Each platform ran three rounds on each of three CPU routes with text, schema, ordered tool calls and cancellation across Chat Completions, Responses and Anthropic Messages. Each route had one slot, a context of 4,096 and a prefill limit of 256. The Magnitude route also passed nine interruptions during prefill and nine during decode across the three platforms.

API conformance and answer quality are separate. The [disconnected Linux Codex trials](https://github.com/nazeeh111/Reflow/releases/tag/v0.1.0) with Qwen3.5 4B Q4_K_M returned 2 of 3 exact file answers and 3 of 3 correct planner answers. The file task failed the three-pass criterion. The Mac replay below uses another model and a direct CPU library probe.

## Regrade the recorded CPU requests

From the root of this evidence checkout, run these commands with Python 3.11 or newer. They read the records without downloading weights or invoking a model.

```sh
python3 -m evidence.preview.replay
python3 -m unittest evidence.preview.test_preview
python3 -m research.analyze evidence/preview/mixed.jsonl
```

The [replay](replay.py) checks the pinned files, uses the existing [CPU grader](../../research/analyze.py) on both recordings and matches completed answers by phase and request name. It recomputes the aggregate digests from the full list, compares the two summaries and recounts the hosted checks. The [tests](test_preview.py) include changed bytes, a missing rejection, a different survivor fingerprint, an incorrect hit after cancellation and a false deadline credit. The [live procedure](../../docs/REPLAY.md#numerical-cpu-probe) requires separate model and library files. Keep the documented fixed seed and change the command’s `--integrity-runs 1` to `--integrity-runs 3` to repeat these settings.

### Integrity

The [clean release recording](mixed.jsonl) used an Apple M4 with 32 GiB of RAM, x86-64 SSE4.2 under Rosetta, llama.cpp, Qwen3 0.6B Q4_K_M and greedy decoding. The probe had two 512-token slots, one decode thread and four prompt threads. Each of three rounds compared eleven predictions with fresh processes. All 33 token IDs and full-logit fingerprints matched. Four predictions per round preceded cancellation. The remaining seven included a surviving request, a replay after interrupted decode, intentional prefix reuse and a replay after interrupted prefill.

At each decode interruption the slot held six prompt tokens and one generated token. Cancellation cleared all seven positions. The separate partial prefill interruption cleared two positions. Both immediate restarts recorded zero hits. Intentional reuse retained three prefix positions. This records logical cache state. The [native Apple CPU controls](../../docs/native-arm.md) show that changing batch shapes can still change logits. The [loader warning](loader.json) in both Rosetta recordings says the loader would override the type of the end-of-sequence token. The controls used the same loader and cannot resolve the warning.

### Mixed requests under load

Every phase offered five short continuations at 0, 0, 120, 240 and 480 ms. The first two had 60 and 90 seconds to finish. The first model step took 124.36 seconds cold and 137.40 seconds warm. The one-minute load averages at phase end were 342.80 and 315.48 on a ten-core host. These times include delays when the process was off CPU. Preparation took 3,042.25 seconds before the timed run. Cold includes process launch. Warm follows in the same process. The filesystem cache was uncontrolled.

| Phase | Correct by deadline | Correct late | Wrong | Rejected in queue | Queue p95 | First token p95 | Finish p99 | Completions/s | Tokens/s | Peak RSS | Host wake p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cold | 0 | 1 | 2 | 2 | 155.91 s | 229.58 s | 229.58 s | 0.0130 | 0.0174 | 602.85 MiB | 20.42 ms |
| Warm | 0 | 1 | 2 | 2 | 153.35 s | 227.31 s | 227.31 s | 0.0132 | 0.0176 | 602.85 MiB | 21.50 ms |

All ten offers were late. Queue and finish times include rejections from the scheduled arrival. First token uses completions. At this sample size queue p95, first token p95 and finish p99 are maxima. RSS is the process lifetime peak. Host wake measures a 50 ms timer's overshoot. Host p99 comes from 4,104 cold and 4,043 warm samples. Only the summary statistics are retained. Both phases met the 2 GiB worker and 150 ms wake limits. Each JSON continuation generated two tokens. Their gaps were 13.73 and 16.05 seconds. The other completions each used one token.

The [previous recording](../mac/preview-mixed.jsonl) at [8abc6ef](https://github.com/nazeeh111/Reflow/commit/8abc6efc63058e5849f6961e59151d1c9971939e) used the same input identities, probe, libraries, arrivals, deadlines and decoding. The five requests that completed in the same phase on both runs had identical output, tokens and fingerprints. The warm sum went from zero to five cache hits. Admission changed and the related sum expired in both current phases. The cache histories differ.

This fixed-seed diagnostic has one cold and one warm phase. It cannot establish a paired interval, general task reliability, a serving gain or physical memory savings. See the separate [held-out studies](../../docs/validation.md), [simulation](../../docs/simulation.md) and [NVIDIA protocol](../../research/NVIDIA.md). There is no GeForce measurement here.

## Review

An independent AI reviewer recounted the pinned CPU rows and installation record. The review identified the prompt positions included in the interrupted decode, the scope of the inventory summaries and the sample sizes behind the percentiles. The reviewer did not execute the packages or independently repeat the measurements on hardware.
