# Install and verify Reflow

The preview includes two native workers. The app needs Python 3.11 or newer. The desktop also needs Tk. The command line and server can run without a display. Model weights and Codex are separate. Use your own licensed GGUF or choose a catalog download during online preparation.

[Preview downloads](https://github.com/nazeeh111/Reflow/releases/tag/v0.1.0) · [Source](https://github.com/nazeeh111/Reflow) · [Security boundaries](../SECURITY.md)

## Before installing

Download the installer, `SHA256SUMS`, `CHECKS.json` and `SOURCE.txt` from the same release. Compare the source revision to the GitHub tag. Compare the entire file hash below with the entry in `SHA256SUMS`. The installers are unsigned and the macOS package is not notarized. A matching hash detects an altered download. It does not replace platform signing or verification of the release publisher. Respect device policy. Build from the [locked sources](../runtime/README.md) if you cannot run unsigned software.

The checksum list also covers `CHECKS.json`. That file binds the installer digest to the source revision and the two GitHub Actions run numbers for building and verifying it. It lists the weight and worker hashes, context, prefill, concurrency and three mixed rounds per tested path. Each cancellation pass requires one observed interruption and an unchanged follow-up result. A missing second lookup is a failed model answer. A capacity refusal or missed call stops release qualification.

To inspect the evidence offline, download the optional `RESULTS.html` and check its digest on the same list. Open the file in a browser and select the scenario and phase. All tables are embedded. The report uses no scripts or network requests.

### macOS 15 or newer on Apple Silicon

The [upstream Apple platform requirements](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/docs/compatibility.md) apply. Use a current Python with Tk, such as the universal installer from [Python.org](https://www.python.org/downloads/macos/). Confirm that `python3 -m tkinter` opens a window. Then verify the package.

```sh
shasum -a 256 Reflow-0.1.0-native-macos.pkg
```

Open the package in Installer, review the destinations and install. Open Reflow from Applications. The CLI is `/usr/local/bin/reflow`. The package uses those paths, so preserve any unrelated files there before installing. Remove the matching application bundle and CLI launcher to uninstall. The private data directory is separate.

### Windows x64

Use an x86-64-v2 or newer processor for Magnitude. For the fallback worker on x64, plan on AVX2, BMI2, FMA and F16C per the [pinned build options](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/ggml/CMakeLists.txt#L127-L155). Older CPUs have not been verified.

Install Python with Tk and the `py` launcher. Check that `py -3 -m tkinter` opens a window. Verify in PowerShell.

```powershell
Get-FileHash .\Reflow-0.1.0-native-windows.zip -Algorithm SHA256
```

Extract the full ZIP and open `Install.cmd`. It installs in your LocalAppData directory and creates a Start menu entry. Setup leaves PATH unchanged. To use the `reflow` commands in this guide, run these lines in each PowerShell session. The PATH change lasts only until you close that window.

```powershell
$folder = Join-Path $env:LOCALAPPDATA 'Programs\Reflow'
$env:Path = $folder + ';' + $env:Path
Get-Command reflow
reflow plan qwen35-08b --context 4096 --concurrency 1
```

If an existing function or alias takes precedence, use `& "$env:LOCALAPPDATA\Programs\Reflow\reflow.cmd"` in place of `reflow`.

Keep the extracted directory for `Uninstall.cmd`. Setup checks the existing installation manifest before replacement and stops if it detects edits or an interrupted upgrade.

### Linux x86-64

The native Debian package targets Ubuntu 24.04 x86-64 with the same CPU requirements as Windows. The planner bounds Linux headroom by visible process and ancestor memory limits. It treats a cgroup v2 high threshold as an additional responsiveness constraint. Check the hash, then install locally with APT.

```sh
sha256sum Reflow-0.1.0-native-linux-amd64.deb
sudo apt install ./Reflow-0.1.0-native-linux-amd64.deb
reflow --version
```

Open Reflow from the application menu, or use `reflow desktop`. Remove the package with `sudo apt remove reflow-local`. For other distributions use the source CLI and build native workers on the target system.

## First session

Use the same context and concurrency throughout. The context includes output. The default listener is authenticated IPv4 loopback on port 9527. CPU is the default device on every platform.

```sh
reflow plan qwen35-08b --context 4096 --concurrency 1
reflow catalog
reflow compare --context 32768 --concurrency 1
```

The optional comparison lists the same catalog with per-model fit and brief CPU test results. The tested Codex setup used one 32,768-token conversation on Qwen3.5 4B. Its arithmetic answers were inconsistent. The [original coding exercise](code-tasks.md) yielded no exact answer in 32 Reflow attempts, including timeouts. For ordered calls with the pinned 0.8B model, use CPU at 4,096 context tokens, one slot and 256 prefill tokens. The [instruction comparison](tool-instruction.md) improved two-call answers on two Linux CPUs. The [first full-context Mac and Windows packages](platform.md) still omitted second calls. A [second instruction](repeat.md) reduced omissions on these builds. It applies only to short, single-turn, greedy streams with one required integer tool and a 128-token allowance. Inspect `repeat_hint` at `/reflow/status` for worker eligibility and send `X-Reflow-Tool-Hint: off` to disable the hint per request. Both platforms still missed calls and the Mac runners failed the responsiveness limit. Check the installed model on your machine. The [earlier worker comparison](tool-choice.md) also tested Portable CPU on the same file. For this exact CPU context, concurrency and prefill, the plan lists two-call evidence for the selected worker under `tool_observation`. This is separate from the Codex sample, local calibration and memory estimate. The desktop shows the relevant limitation before download. The Codex suggestion uses historical Linux observations for the model and engine. Its recorded worker hash identifies that earlier build. In `compare`, `worker_check` is `not-installed` for a historical pre-installation suggestion and `matched` for a matching executable. A different or unreadable worker suppresses the suggestion. This leaves the historical observations and the memory estimate visible. `not-applicable` means the requested workload or model lacks a fitting sample. Setting `REFLOW_BIN` or selecting a portable override withholds the stock profile's evidence. A blank suggestion means no supported observation at those settings and capacity. It does not prevent a licensed import.

Review license terms on the publisher's model page before accepting them. [0.8B](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF), [2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF) and [4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) use Qwen3.5 Q4_K_M in Magnitude. [Qwen3 0.6B](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) uses Q8_0 on the portable worker. Selecting a different model changes both quality and cost. It cannot establish a serving gain.

```sh
reflow fetch qwen35-08b --context 4096 --concurrency 1 --accept-license Apache-2.0
reflow serve qwen35-08b --context 4096 --concurrency 1
```

Repeat the same `fetch` command after a network interruption. Reflow requests the remainder and verifies the complete SHA-256 before installation. If the partial file fails that check and the server confirms the requested range is already past the end, Reflow requests the entire file once. It checks the replacement headers before writing. A matching complete file needs no further transfer.

An over-budget plan stops before transfer. The [capacity guide](PLANNING.md) explains how to keep the requested parallel count with a shorter context. CPU Magnitude accepts a prefill step of at most 512 tokens. A prompt can span multiple steps. The engine rechecks working memory during startup. A forecast can pass while the engine refuses an allocation, especially when other programs become active. A smaller context and prefill setting can reduce working memory. If an engine refuses to start, keep the failure and recheck available capacity before retrying. At the selected context, `estimated_slot_limit` gives the largest number of requests the memory estimate allows, capped at 32. A smaller count may finish earlier on CPU. `disk_needed` is an upper bound for additional weight storage. Leave room for filesystem metadata and local kernel caches too. Choose Resume or repeat the same fetch command after an interruption. An ignored HTTP Range triggers a fresh transfer. Reflow verifies the complete file before use. If memory is unknown, determine available memory before using `--allow-unknown`. The first load can spend minutes preparing local kernels. For Magnitude, `--tuning-seconds 2` optionally limits the search portion of startup and uses a separate cache. It cannot bound total load time. Keep the server running and open another terminal.

```sh
reflow chat qwen35-08b "Return only the digit 6."
reflow calibrate qwen35-08b --context 4096 --concurrency 1
reflow plan qwen35-08b --context 4096 --concurrency 1
```

For short required integer calls on the pinned Linux Qwen3.5 0.8B worker, use 4,096 tokens and one slot. Select **2 s tuning + tool hint** on the desktop or add `--tuning-seconds 2` to `serve` with the default CPU threads and prefill of 256. The option starts off. [The two measured Linux jobs](guidance.md) cover just that profile. The hint is an extra instruction. Send `X-Reflow-Tool-Hint: off` to leave a request unchanged.

Check the actual answer. A successful connection does not establish model suitability. Calibration runs short local arithmetic prompts at the selected concurrency. Its median covers exact answers only. Zero correct answers leaves that value empty. New records distinguish a different integer spelling or value, a non-integer reply and an incomplete stream without keeping the generated text. Results identify the worker, model, thread settings, device, tuning budget and workload. They cannot predict complex coding ability. Desktop controls operate on the same local store. The CLI also exposes explicit device and worker options. A source build with the corresponding backend and driver is required for acceleration. A failed accelerator launch stops. To retry on CPU, keep the same weights and pass `--device cpu`.

For the catalog Qwen3 0.6B Q8_0 file and identical imports on the CPU llama.cpp worker, unexpected text on every attempt triggers a separate [JSON calibration](qualification.md#why-did-the-06b-calibration-show-no-time). Each format uses the requested number of rounds at the chosen concurrency. The original score and timing stay separate. The outer `calibration_seconds` and `total_attempts` include the additional phase when present. A fast JSON reply cannot establish general coding quality.

### CUDA estimates

For a device forecast, use `--device cuda` with `plan` or `compare`. Reflow reads one device from [NVIDIA's system management interface](https://docs.nvidia.com/deploy/nvidia-smi/index.html). The [CUDA visibility setting](https://docs.nvidia.com/cuda/cuda-programming-guide/05-appendices/environment-variables.html) can change which device the worker sees. Reflow accepts a single index or a unique GPU UUID prefix. With several devices and no unambiguous selection, hidden devices, a partition identifier or a missing reading, the result is unknown unless another bound already rules out the workload. It never adds free memory across GPUs. A failed reading remains unknown for the whole catalog comparison.

You can supply `--vram-mib` to explore an explicit free-memory budget. This is an estimate only. It does not verify a CUDA build or device placement. The download and launch commands take fresh readings. Use CPU on a system without a usable GPU.

### Check the running worker

With no other clients using the server, select **Check APIs** in the desktop or run the command below. The model name must match the installed file and active server. This example uses the first-session model.

```sh
reflow check qwen35-08b
```

The check sends three waves of synthetic text, structured-output and ordered tool requests. It then cancels a live stream on each API and checks the next answer. It exercises the local model and warms its caches. It does not execute tools, fetch weights or edit your profile. The desktop shows a summary. The command reports all twelve checks, including failures, worker and model hashes, gateway waits and elapsed times. It exits with a nonzero status if any check fails. A failure can reflect the model's answer even when the connection worked. Keep this separate from a timed replay.

### Portable CPU mode

Qwen3.5 uses Magnitude by default. On small Apple Silicon runners we saw a second capacity check refuse the model even after a positive preflight. To use the same file through the bundled llama.cpp CPU worker, stop the current server, select **Portable CPU** in the desktop, or use the following commands.

```sh
reflow plan qwen35-08b --portable --context 4096 --concurrency 1
reflow serve qwen35-08b --portable --context 4096 --concurrency 1
```

On the Mac CPU path, the 0.8B Magnitude estimate reports **Fit uncertain** with less than 256 MiB remaining after the estimated load and system reserve. [Observed launches and refusals overlapped](validation.md#mac-launch-uncertainty) in that range. Normal downloads and launches stop. Close memory-intensive apps and check again, or plan the same weights using Portable CPU.

If needed, fetch the model with the same plan arguments and explicit license acceptance. A portable Qwen3.5 plan includes a separate uncalibrated working allowance. Select the same option on subsequent plans to retrieve a matching local calibration. Restart without the option to return to Magnitude. No conversation, KV cache or worker timing is transferred between engines. Output can differ even with the same weights. The option is CPU only and cannot be combined with kernel search settings.

## Offline import and agents

On a disconnected machine, use the installed binary and verified local weights. Import requires a single regular GGUF v3 file, its publisher's SHA-256 and the license ID. No repository code is loaded.

```sh
reflow import local /path/to/model.gguf --sha256 PUBLISHER_SHA256 --accept-license LICENSE_ID
reflow serve local --device cpu --context 32768 --concurrency 1
```

An optional, separately installed Codex CLI can use the local provider. Linux also needs a functional read-only sandbox. Follow the [Codex sandbox setup](https://developers.openai.com/docs/sandboxing) for your distribution. Run the following in a disposable task folder with trusted test inputs while the local server is listening.

```sh
reflow connect local
reflow codex "Read the project README and return the name of the package."
reflow disconnect
```

The profile lives inside Reflow's private home. It selects text tools, read-only execution and the local provider. It never imports a user's normal Codex credentials. Disconnect removes unchanged generated settings and preserves edits. An agent is separate executable software. Disconnect networking at OS level when you require an independently verifiable air gap.

For a non-loopback listener specify a numeric address, `--cert` and `--tls-key` for TLS. Use a certificate trusted by the client. Every request needs a bearer token or Anthropic API key header even on loopback. Copy the output of `reflow key` only into a trusted private client. The worker itself stays private.

## Data and removal

The default data location is `~/.reflow` or the selected `--home`. It contains local weights, resumable partials, kernel caches, the access key and managed settings. Stop the service before moving this directory. Uninstalling the program leaves it intact. Use `reflow disconnect` before uninstalling if you want to undo the managed agent setup. Never publish this directory.

For the installed Magnitude worker, the first completion supplies a reference in its own cache partition. Three pairs of probes interrupt a partial prefill and a decode with at least two visible chunks. Each interruption shares a new partition only with its follow-up. The [installer test](../tools/installed.py) requires one recorded cancellation, an identical decoded answer hash and matching prompt and completion token counts. The release report stores the observed progress and reference counts. These observations cannot establish when physical memory was freed.
