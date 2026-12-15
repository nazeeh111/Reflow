Reflow is a free Apache-2.0 local inference preview for coding agents. It includes a desktop, a headless CLI, authenticated streaming APIs, CPU workers, a memory planner and a reversible Codex profile.

**Requirements** — Install Python 3.11 or newer with Tk. Choose the package matching your OS and architecture. Verify the installer against SHA256SUMS. SOURCE.txt records the exact Git revision. CHECKS.json lists the results by installer, worker and round. These are unsigned preview builds. macOS notarization is unavailable.

- On Apple Silicon with macOS 15 or newer, open the PKG installer. For a tight memory budget, use Portable CPU with the same GGUF.
- Windows x64 users can extract the ZIP and run Install.cmd.
- Ubuntu 24.04 x86-64 users can install the local DEB with APT.

Weights and the Codex CLI are separate. Use your own licensed GGUF file or choose an explicit verified download. Inference runs locally without a Reflow account. Select **Check APIs** or run `reflow check MODEL` against the idle local server to test text, JSON, ordered calls and answers after cancellation.

[Install and verify](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/INSTALL.md) · [Measurements and limits](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/evidence.md) · [Source and build](https://github.com/nazeeh111/Reflow/tree/v0.1.0)

## What to expect

- **Tool calls.** On Qwen3.5 0.8B, try 4,096 context tokens, one slot and 256 prefill tokens. On the [tested Linux CPU profile](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/guidance.md) use default threads and select **2 s tuning + tool hint** or add `--tuning-seconds 2`. The instruction earned 360 credits on 360 short requests. On the [tested Mac and Windows profiles](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/repeat.md), a repeated-call hint reduced omissions. Both builds still missed calls. The Mac hosts exceeded the timer limit in that study. Send `X-Reflow-Tool-Hint: off` to opt out.
- **Model quality.** An [installation rehearsal](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/qualification.md#three-platform-rehearsal-after-the-linux-instruction-change) passed the API checks. All nine plain arithmetic answers from the imported 0.6B file included unexpected text. All nine structured replies were correct.
- **Codex.** The 4B model solved five of six file tasks in a repeated session. A separate fixed-revision check passed 36 API probes and two of three file tasks. The [ordinary planner test](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/planner-steps.md) recorded 61 correct and 33 on time out of 72. A [controlled follow-up](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/planner-greedy.md) on different hosts and questions recorded 72 correct and 63 on time out of 72. A [third study](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/planner-matched.md) with both requests matched recorded 72 correct and 36 on time. Changing the prefill setting gained no credits. The [diagnosis study](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/code-tasks.md) recorded zero exact answers in 32 original-prompt trials per worker. A [local formatting follow-up](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/extraction.md) helped on new modules and failed the reliability rule.
- **Performance.** The [CPU comparison](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/evidence.md) lost a correct answer. No repeatable serving gain, tuned NVIDIA advantage or GPU memory saving has been demonstrated.

Open the optional `RESULTS.html` download locally for scenario comparisons, measured CPU controls and disconnected Codex results. Its digest is in `SHA256SUMS`. The source includes an [offline scheduling simulation](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/simulation.md) with matched memory, capture and batching controls. Simulated outcomes are separate from hardware measurements.
