# Can a general instruction restore both requested calls?

The [initial package](qualification.md) missed the second lookup on Windows and macOS. Two short system instructions each restored that one example. The first candidate, which explicitly requested order, **failed the prospective comparison on both platforms**. The application did not adopt it. The [next experiment](repeat.md) tested the other instruction on a new draw.

[Original protocol](../research/PLATFORM.md) · [First draw](https://github.com/nazeeh111/Reflow/actions/runs/49235023977) · [Windows recovery with original seed](https://github.com/nazeeh111/Reflow/actions/runs/49236020507) · [Grader](../research/platform_calls.py) · [Observations and job links](../evidence/README.md)

## What changed?

> Emit all requested tool calls in the same response, in order. Use a separate call for each set of arguments.

Each pair used a fresh prompt-cache partition on each side. The treatment added only the instruction above to the system field. Six rounds per panel tested new one-digit and two-digit pairs as well as one and three calls. Every task used Chat Completions, Responses and Anthropic Messages. The three protocols share the same values in a round. The first half of the rounds preceded the six prefill and decode interruptions, the second half followed them.

The installers used the [original build](https://github.com/nazeeh111/Reflow/actions/runs/49231661688). Each job had one Magnitude session on CPU, Qwen3.5 0.8B Q4_K_M, 4,096-token context, 256-token prefill, one slot, greedy sampling and a 128-token cap. The workers used two threads on the three-core Apple Silicon runners and the default on the four-vCPU Windows runners. Service started after the installed worker reported ready. The 60-second deadline included the queue and decoding the stream. The client dispatched serially. External networking was available. These are local tool requests with synthetic arguments. No tool ran.

## First attempts

Each arm received 72 offers per panel. The primary interval measures the change in credited double calls per round of six. It resamples the six entire paired rounds 4,000 times. Enumerating all 46,656 ordered resamples gives the same limits. No earlier correct answer was lost. All single and triple requests passed.

| Original → explicit order | Correct | Credited | Primary 95% interval | Qualified |
| --- | ---: | ---: | ---: | --- |
| [Mac A](../evidence/serving/platform-mac-a.jsonl) | 54 → 69 | 0 → 0 | [0, 0] | No |
| [Mac B](../evidence/serving/platform-mac-b.jsonl) | 57 → 72 | 0 → 0 | [0, 0] | No |
| [Windows A](../evidence/serving/platform-windows-a.jsonl) | 45 → 72 | 45 → 72 | [3.50, 5.50] | Yes |
| [Windows B recovery](../evidence/serving/platform-windows-b.jsonl) | 66 → 72 | 66 → 72 | [0, 2] | No |

All 576 observed streams completed before deadline without rejection. **An additional 144 planned offers never started.** The [original Windows B job](../evidence/serving/platform-windows-b-setup.jsonl) stopped on an invalid HTTP status during startup, earning zero. Its recorded seed was reused only after the launcher waited for the authenticated service's port announcement. The original result remains in the denominator. Across all five attempts 255 of 720 planned offers earned credit. The original package still failed its unchanged mixed suite after each completed comparison. The diagnostic responses earn no release credit.

The order instruction missed the second argument in the Mac A two-digit pair 50 then 20 on all three APIs. Both conditions missed it. Windows B improved in only two of six rounds. Its interval includes zero. Panel A's single-digit pairs started with 1 to 4 and panel B's with 5 to 9. The initial draws varied between platforms. These data cannot isolate the effects of the question, OS, hardware or compiled worker.

## Time and memory

| Panel | Ready s | p95 elapsed s | p95 queue ms | Peak RSS GiB | Worst round p99 wake ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mac A | 193.27 | 8.62 → 8.34 | 1.577 → 2.083 | 1.297 | 152.08 |
| Mac B | 118.47 | 7.04 → 7.31 | 0.641 → 0.461 | 1.308 | 151.66 |
| Windows A | 103.45 | 9.14 → 9.56 | 0.270 → 0.268 | 1.216 | 27.09 |
| Windows B recovery | 133.58 | 9.05 → 9.29 | 0.297 → 0.281 | 1.145 | 17.19 |

The 3 GiB cap covered sampled RSS across the launcher's descendants, including the worker. Shared memory can count multiple times. Both Mac jobs breached the 50 ms host wake limit in every round. A correct answer in such a round earns zero. No GPU was used. Changes to the prompt and closed-loop arrival times prevent any inference about serving speed.

To check all four summaries against the recorded draws and each individual request, run the following from the source directory.

```sh
python3 -m unittest tests.test_platform_calls
python3 -m research.platform_calls evidence/serving/platform-windows-b.jsonl
```

## Why did Mac answers earn zero?

The same low-duty thread overshot a 50 ms wait by 76–80 ms at p99 in the three unloaded intervals **without a model**. [The first control](../evidence/qualification/mac-timer-first.json) compared the same event wait, sleep and select on a separate macOS 15.8.3 arm64 runner. Each of the six intervals lasted at least 25 seconds. The memory sampler and one or two busy CPU processes were added and removed in stages. No model, installer or server ran. The worst p99 while both CPU jobs ran was 81.13 ms for the event wait. The overshoot was already above the limit at idle.

[The next control](../evidence/qualification/mac-timer-desktop.json) ran the same sequence with the Reflow desktop open, using an empty temporary library. A separate Tk callback due every 50 ms recorded the event loop's overshoot. Its idle p99 ranged from 68.43 to 78.37 ms. Both checks failed the original limit even at idle. These observations cannot establish the cause of the larger delays during inference or predict latency on a physical Mac. There is no subtraction of idle delay from a measured task.

[Headless job](https://github.com/nazeeh111/Reflow/actions/runs/49238251051/job/151478244460) · [Desktop job](https://github.com/nazeeh111/Reflow/actions/runs/49239547201/job/151482464516) · [Test stages](../research/host_delay.py) · [Event loop measurement](../research/foreground.py)

Changing to the other [standard Apple Silicon image](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) gave a similar result. On [macOS 26.7.3](https://github.com/nazeeh111/Reflow/actions/runs/49240264860/job/151484809399) the event wait missed the limit in all six intervals. Idle event p99 ranged from 76.95 to 78.89 ms and the visible desktop from 74.10 to 80.52 ms. [Recorded intervals](../evidence/qualification/mac-timer-26.json)

A [fourth job](https://github.com/nazeeh111/Reflow/actions/runs/49240966769/job/151487115908) paired the ordinary client with an [explicit user-initiated activity allowing idle sleep](https://developer.apple.com/documentation/foundation/processinfo/activityoptions/userinitiatedallowingidlesystemsleep). The client used the same [two load levels in reverse order](../research/activity.py) on macOS 15.8.3. Event wait p99 was 76.59–96.03 ms ordinarily and 76.93–80.17 ms during an activity. All eight Tk intervals missed the limit as well. The reported client thread class and process background flag were unchanged. The temporary activity ended after each measured interval. Reflow makes no change to priorities or system settings. These controls give no evidence that marking the client active resolves the delay. [All eight observations](../evidence/qualification/mac-timer-activity.json)

[Repeating the eight intervals on macOS 26.7.3](https://github.com/nazeeh111/Reflow/actions/runs/49259451333/job/151549434391) found event p99 of 77.38–85.21 ms ordinarily and 77.70–84.30 ms during an activity. The corresponding Tk ranges were 75.70–93.76 and 75.26–80.99 ms. Every interval missed the same 50 ms bound. This machine ran the visible client without a model. [Raw observations](../evidence/qualification/mac-timer-activity26.json) · [Recount](../tests/test_package_calls.py)
