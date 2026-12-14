Reflow is a free Apache-2.0 local inference preview for coding agents. It includes a desktop, a headless CLI, authenticated streaming APIs, CPU workers, a memory planner and a reversible Codex profile.

**Requirements** — Install Python 3.11 or newer with Tk. Choose the package matching your OS and architecture. Verify the installer against SHA256SUMS. SOURCE.txt records the exact Git revision. CHECKS.json lists the results by installer, worker and round. These are unsigned preview builds. macOS notarization is unavailable.

- On Apple Silicon with macOS 15 or newer, open the PKG installer. For a tight memory budget, use Portable CPU with the same GGUF.
- Windows x64 users can extract the ZIP and run Install.cmd.
- Ubuntu 24.04 x86-64 users can install the local DEB with APT.

Weights and the Codex CLI are separate. Use your own licensed GGUF file or choose an explicit verified download. Inference runs locally without a Reflow account. Select **Check APIs** or run `reflow check MODEL` against the idle local server to test text, JSON, ordered calls and answers after cancellation.

[Install and verify](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/INSTALL.md) · [Measurements and limits](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/evidence.md) · [Source and build](https://github.com/nazeeh111/Reflow/tree/v0.1.0)

The reviewed CPU comparison lost a correct answer. For two ordered calls on Qwen3.5 0.8B, use the pinned CPU file at 4,096 context tokens, one slot and 256 prefill tokens. A [scoped instruction change](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/tool-instruction.md) improved correct answers on two Linux CPU hosts. Other settings retain the earlier instruction and may miss the second call. On the [tested Mac and Windows builds](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/repeat.md), a repeated-call hint reduces omissions on short, required integer-tool requests. To disable it, send `X-Reflow-Tool-Hint: off`. Both builds still missed calls and the Mac hosts exceeded the timer limit. The 4B model passed five of six file tasks in a repeated session. In a separate fixed-revision check, it passed all 36 API probes and two of three Codex tasks. The [code diagnosis study](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/code-tasks.md) recorded zero exact answers in 32 trials with the original prompt on each worker. See [agent trials](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/validation.md) before choosing weights. No speedup, tuned NVIDIA comparison or GPU memory saving is claimed.

Open the optional `RESULTS.html` download locally for scenario comparisons and a separate CPU results table. Its digest is in `SHA256SUMS`. The source includes an [offline scheduling simulation](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/simulation.md) with matched memory, capture and batching controls. Simulated outcomes are separate from hardware measurements.
