# Runtime provenance

The primary engine is [Magnitude at 7b6ee694](https://github.com/magnitudedev/magnitude/tree/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference). [The patch](reflow.patch) is relative to the repository root. It changes the standalone CLI, the CPU worker pool limit, Messages format adaptation and one conditional template instruction. The default scheduler, state owner, kernel code, numerical profiles, batch selection and allocator are upstream. The CLI no longer opens a trace exporter. It requires an independent worker credential on every route, binds to IPv4 loopback and accepts a bounded conversation count for state planning. Setting REFLOW_CPU_WORKERS caps available CPU participants before SMT placement. The default remains upstream. The Messages adapter maps output_config.format to the engine's existing JSON Schema constraint.

[The tool instruction study](../docs/tool-instruction.md) tested whether an extra sentence changes ordered calls. The Python launcher sets `REFLOW_SINGLE_FUNCTION_GRAMMAR=1` for the exact 0.8B Q4_K_M digest on CPU at 4,096 context tokens, one conversation and 256 prefill tokens. It ignores an inherited value. Only a required or named request with parallel calls permitted and exactly one offered and retained function skips the extra sentence. Validation, name filtering, the required grammar and response parser stay in place. Other profiles retain the upstream prompt. The two research workers can still be built from the verified earlier overlay.

Follow [a real streamed request](../docs/trace.md) from the HTTP handler to the scheduler, including the timing limits of its progress events.

Build from a clean project root with Git, the upstream Rust 1.91.1 toolchain, a C++ compiler, Python 3.11+ and CMake. On Windows use a Visual Studio developer shell. Toolchain installation, fetching and compiling are online preparation steps. Check out the exact revisions and lock Cargo dependencies with the included builder.

```sh
python3 tools/build.py --test --baseline
python3 -m reflow --help
```

The optional --offline build needs both pinned Git directories under build/ and a populated Cargo cache. Files from reflow/bin/ are generated locally. The unmodified control remains under build/ and should only be used on a network-isolated benchmark host. It lacks the production access controls. Never expose a baseline server to a shared network.

The Qwen3 0.6B control uses [llama.cpp at aa16847d](https://github.com/ggml-org/llama.cpp/tree/aa16847d7c49c1094d076dc8e1cdd2413b485a98). Its GGUF architecture is qwen3. This differs from the pinned Magnitude registry's qwen35 family. The [fallback adapter patch](llama.patch) forwards Messages output schemas to the native grammar, closes each Messages block before opening its successor and emits the final Responses argument event. It changes wire handling only. It does not reorder or synthesize calls or fix model answers. The fallback build disables its embedded UI, downloads of prebuilt UI assets, OpenSSL and subprocess support.

The primary choice follows GGUF architecture. An explicit `--portable` request for Qwen3.5 selects [llama.cpp's matching model family](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/src/models/qwen35.cpp) on CPU. The server never switches engines during a request or changes weights. A new worker starts with an empty prompt cache. Local CPU mode disables layer and KV offload. Only installed, verified GGUF files are passed to the workers. No model repository executable or Python extension is imported.

For the offline CPU instrument, compile [cpu_probe.cpp](../research/cpu_probe.cpp) against the same pinned llama.cpp headers and libraries. Include include/ and ggml/include/, and link llama, ggml and ggml-base. Use a trusted directory for dynamic CPU backends. Running the instrument does not start a network service. See the [measurement protocol](../research/PROTOCOL.md).
