# Reflow

**Local inference for coding agents, with a memory plan before the first download.**

Reflow combines a desktop, a headless CLI and an authenticated server around [Magnitude’s inference engine](runtime/README.md). Its research tools measure which requests finish correctly by their deadlines. Both interfaces use the same local model store. A compatible llama.cpp worker covers Qwen3, which the pinned Magnitude engine does not register. For Qwen3.5 you can also select Portable CPU or pass `--portable` to use the same verified GGUF through llama.cpp. Worker changes require a fresh launch. Reflow never substitutes another model.

**0.1.0 preview** · Apache-2.0 · Python 3.11+ · No hosted inference, accounts or usage reporting. Model licenses are separate.

[Preview installers and checksums](https://github.com/nazeeh111/Reflow/releases) · [Run from source](https://github.com/nazeeh111/Reflow/blob/main/README.md#check-fit-offline) · [Install on macOS, Windows or Linux](docs/INSTALL.md) · [Build from source](runtime/README.md) · [Trace a request](docs/trace.md) · [Codex and CPU results](docs/validation.md) · [Replay](docs/REPLAY.md) · [Independent review](docs/review.md) · [Simulation](docs/simulation.md) · [Raw observations](evidence/README.md)

No repeatable increase in correct tasks by deadline over Magnitude has been established. On two CPU hosts, the first JSON and tool-argument delta events arrived earlier with the stock trace exporter disabled. The first selected comparison lost a correct answer. Two separate three-job checks each passed all 36 API probes. Codex solved [two of three file tasks](docs/project-check.md#repeat-on-the-installer-candidate) on an earlier revision and [one of three](docs/qualification.md#what-happened-on-8abc6ef) on a later one. Verify the model’s answers. Consumer NVIDIA results are unverified.

For the disconnected planner task, [normal client settings](docs/planner-steps.md) produced 61 correct answers and 33 deadline credits in 72 attempts. A [separate test with explicit decoding](docs/planner-greedy.md) produced 72 correct answers and 63 deadline credits in 72 attempts. The hosts and questions changed between studies. The results cannot isolate the effect of decoding. A [third study](docs/planner-matched.md) matched both model requests within each pair. All 72 answers were correct. Intel earned all 18 deadline credits at each prefill setting. AMD earned none. Reflow keeps the 256-token default.

The [separate simulation](docs/simulation.md) tests what happens when graph capture competes with the KV pool. Under tight modeled capacity, smaller prefill chunks preserved more timely completions than surrendering a 336 MiB slab. Open [evidence/simulation/results.html](https://github.com/nazeeh111/Reflow/blob/main/evidence/simulation/results.html) on main, or the same path from a clone, to inspect all six scenarios offline. The scheduler remains unchanged.

## Check fit offline

**Over budget?** `estimated_context_limit` gives the largest memory-feasible
context at the requested concurrency. The [worked 4 GiB example](docs/PLANNING.md)
shows why four 4,096-token conversations can fit while 4,097 tokens each exceed
the budget. Signed byte margins show how much room remains after reserves.

From the repository root, with Python 3.11 or newer, no dependencies or weights are needed for this first command. On Windows use `py -3` in place of `python3`.

```sh
python3 -m reflow plan qwen3-06b --context 4096 --concurrency 4 --ram-mib 8192
python3 -m reflow compare --context 32768 --concurrency 1
```

The first plan reserves 1.75 GiB for dense KV alone. Change the number of parallel requests to see the cost. Omit `--ram-mib` to read currently available RAM. Workload fit is an estimate. It includes a system reserve and working space. `estimated_slot_limit` gives the largest memory-feasible count up to 32 at the same context, device and reserve. It makes no prediction about speed. A missing measurement stays unknown. Nothing is downloaded by this command.

The comparison shows each catalog model's memory estimate and a separate CPU task observation tied to its exact weight digest. A Codex suggestion requires a fitting, previously tested workload. Before installation it is labeled historical. A different or unreadable local worker rules it out. An [instruction change](docs/tool-instruction.md) improved two-call requests on Qwen3.5 0.8B on both tested CPU hosts. It applies to the pinned file at 4,096 context tokens, one slot and a 256-token prefill. The [separate worker comparison](docs/tool-choice.md) covers Portable CPU with the same file. On the pinned Linux CPU worker, select **2 s tuning + tool hint** or add `--tuning-seconds 2` to `serve` for the [measured Linux instruction](docs/guidance.md). It earned 360 of 360 credits in a targeted two-job study. The [tested Mac and Windows workers](docs/repeat.md) use an extra instruction on short, required integer tool calls. Send `X-Reflow-Tool-Hint: off` to disable it. Both still missed calls and the Mac runners exceeded the responsiveness limit. Qwen3.5 4B completed some disconnected Codex file tasks and made arithmetic errors. On a separate [code diagnosis exercise](docs/code-tasks.md), neither worker earned an exact answer. A [separate formatting call](docs/extraction.md) recovered 23 of 32 diagnoses on new modules, with eight wrong operators and a timeout. It failed the reliability check. These checks cannot rank general coding ability.

## Use a local model

On Windows, follow the [PowerShell setup](docs/INSTALL.md#windows-x64) in each new terminal or use the full path to `reflow.cmd`.

Use a [native installer](docs/INSTALL.md) or [build the workers](runtime/README.md) before serving. In an installed copy, use `reflow` in place of `python3 -m reflow`. The desktop uses Tk. The commands below use the same backend without a GUI. Review the [Qwen3.5 model license and publisher](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF) before choosing to fetch.

```sh
python3 -m reflow desktop
python3 -m reflow catalog
python3 -m reflow fetch qwen35-08b --context 4096 --concurrency 1 --accept-license Apache-2.0
python3 -m reflow serve qwen35-08b --context 4096 --concurrency 1
```

Only `fetch` requests model bytes. Repeat an interrupted download to resume. The plan accounts for the staged portion on disk. Installation requires the final digest to match. To import a single-file GGUF v3 instead, supply its independently trusted publisher SHA-256 and the license you have permission to use.

```sh
python3 -m reflow import local /path/to/model.gguf --sha256 PUBLISHER_SHA256 --accept-license LICENSE_ID
python3 -m reflow list
```

In a second terminal, try a prompt, calibrate the exact active workload or run an installed Codex CLI with an isolated profile.

```sh
python3 -m reflow chat qwen35-08b "Return the number of days in a week."
python3 -m reflow calibrate qwen35-08b --context 4096 --concurrency 1
python3 -m reflow plan qwen35-08b --context 4096 --concurrency 1
```

For a separate Codex exercise, stop the first server. The tested 4B agent configuration requires more RAM and its own licensed download. [Check its license](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) before proceeding.

```sh
python3 -m reflow plan qwen35-4b --context 32768 --concurrency 1
python3 -m reflow fetch qwen35-4b --context 32768 --concurrency 1 --accept-license Apache-2.0
python3 -m reflow serve qwen35-4b --context 32768 --concurrency 1
```

In your task directory, run the following using the installed CLI and an independently installed Codex CLI.

```sh
reflow connect qwen35-4b
reflow codex "Read README.md and list the commands in its first example."
reflow disconnect
```

Connection setup operates inside Reflow’s private directory. It leaves the normal Codex home untouched. Disconnect refuses to delete changed files. Calibration records the success rate and timing for that local configuration. It is separate from the serving experiment.

## Local service

The default is `http://127.0.0.1:9527`. Clients must send a bearer credential or an Anthropic `x-api-key`. The `key` command prints the credential to your terminal. Keep it private. Do not paste it into an issue. Remote listeners require a certificate and key using `--cert` and `--tls-key`. Keep the worker on loopback. This is a single-user service.

| Endpoint | Job |
| --- | --- |
| `GET /v1/models` | Check the active local model |
| `GET /reflow/status` | Read worker identity and admission counters |
| `POST /v1/chat/completions` | Chat Completions |
| `POST /v1/responses` | Stateless Responses over HTTP and SSE |
| `POST /v1/messages` | Anthropic Messages |
| `POST /v1/messages/count_tokens` | Count a Messages prompt |

Send uncompressed text JSON requests with Content-Length. Closing an active stream closes the upstream request. Tool calls describe actions for your client. Reflow does not execute tools. Model-hosted code, remote media, server-side conversation storage and background inference are disabled. Read the [security boundaries](SECURITY.md).

## Reproduce the checks

```sh
python3 -m unittest discover -v
python3 -m research.conformance qwen3-06b --mixed
```

The first command uses no network or weights. The second expects the running Qwen3 0.6B server. With an installed copy, use `reflow check qwen3-06b` or **Check APIs** in the desktop. Keep the server idle during the test. Replace the name with the model you are serving to test it. It fails on missing, truncated, reordered or incorrect responses. The [research protocol](research/PROTOCOL.md) and [acceptance criteria](docs/acceptance.md) distinguish library controls from application and agent results.
