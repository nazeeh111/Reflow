Reflow is a free Apache-2.0 local inference preview for coding agents. It includes a desktop, a headless CLI, authenticated streaming APIs, CPU workers, a memory planner and a reversible Codex profile.

**Requirements** — Install Python 3.11 or newer with Tk. Choose the package matching your OS and architecture. Verify the installer against SHA256SUMS. SOURCE.txt records the exact Git revision. These are unsigned preview builds. macOS notarization is unavailable.

- macOS Apple Silicon users can open the PKG installer.
- Windows x64 users can extract the ZIP and run Install.cmd.
- Ubuntu 24.04 x86-64 users can install the local DEB with APT.

Weights and the Codex CLI are separate. Use your own licensed GGUF file or choose an explicit verified download. Inference runs locally without a Reflow account.

[Install and verify](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/INSTALL.md) · [Measurements and limits](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/evidence.md) · [Source and build](https://github.com/nazeeh111/Reflow/tree/v0.1.0)

The reviewed CPU comparison lost a correct answer. Qwen3.5 0.8B missed the ordered tool task on all three APIs. The pinned 4B setup passed 36 API checks across three runs and solved two of three Codex tasks. See [agent trials](https://github.com/nazeeh111/Reflow/blob/v0.1.0/docs/validation.md) before choosing weights. No speedup, tuned NVIDIA comparison or GPU memory saving is claimed.
