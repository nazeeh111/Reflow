# From one real request to the scheduler

The [first disconnected job](https://github.com/nazeeh111/Reflow/actions/runs/48942565027/job/150530772205) asked for the number of hours in two days. The first stock response began in **211.68 ms** and ended in **301.86 ms**. Its entire text was `16`. All six responses were wrong. A fast first token did not solve the task.

[Complete records including failures](../evidence/serving/first-trace.jsonl) · [Client at the tested revision](https://github.com/nazeeh111/Reflow/blob/843c4e9e0adfa83949696e2dfd33de0df5c01976/tools/live.py#L113-L135) · [Upstream inference source](https://github.com/magnitudedev/magnitude/tree/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference)

## A request you can inspect

This synthetic development prompt went through a real Qwen3.5 0.8B Q4_K_M model on an AMD EPYC 9V74 Linux runner with four logical CPUs. The model digest was `bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517`. It had one 32,768-token conversation and a 256-token prefill limit. The run had loopback networking only. Leave the unprotected stock server inside an isolated benchmark environment.

```json
{
  "model": "qwen35-08b",
  "messages": [{"role": "user", "content": "Return only the number of hours in two days."}],
  "stream": true,
  "stream_options": {"include_usage": true},
  "temperature": 0,
  "max_tokens": 64,
  "enable_thinking": false
}
```

The instrument used `POST /v1/chat/completions` and requested native progress. Below, client times are relative to request start and rounded to three decimals. The source identifies the code behind the events. No per-function profiler or GPU telemetry was active.

| Client time | Observation on the first stock request | Code path |
| ---: | --- | --- |
| 0.000 ms | Start a streaming request | The [route](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/lib.rs#L131) uses the [chat adapter](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/chat.rs#L1739-L1793) and binds a model. |
| 0.539 ms | Preparing | [The invocation](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/engine.rs#L53-L81) starts [session preparation](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/src/chat/session.rs#L110-L158) and forwards events. |
| 3.654 ms | Queued | The session requests [admission with a lease](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/src/chat/session.rs#L159-L187). Queue notification follows admission. |
| 211.578 ms | Prefill progress, 22 prompt tokens and zero cache hits | [The session polls for progress](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/src/chat/session.rs#L197-L227). The [scheduler](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/scheduler/src/owner.rs#L3110) selects work and can [look up reusable state](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/scheduler/src/owner.rs#L3465-L3488). |
| 211.640 ms | Generating | [Received output enters the stream parser](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/src/chat/session.rs#L236-L256). |
| 211.680 ms | First nonempty text delta | The client checks the content field. Empty frames and progress events do not end this clock. |
| 301.864 ms | Stream finished | The engine reported 22 input tokens, three completion tokens and 25 tokens in total. The answer failed the exact check for `48`. |

The [status interval is 200 ms](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/src/chat/session.rs#L74). A prefill notification with zero completed tokens describes a sampled state. Its arrival cannot identify the instant prefill started. The gap after the queued notification was 207.924 ms. The engine separately reported 207.955 ms of prompt work. Those measurements overlap. Adding them or treating the entire gap as scheduler delay would misattribute the time.

## Three paths through the same weights

Startup is measured separately in seconds. The other columns use milliseconds. The direct overlay changes the CLI. The product adds [client authentication and bounded admission](https://github.com/nazeeh111/Reflow/blob/843c4e9e0adfa83949696e2dfd33de0df5c01976/reflow/server.py#L164-L279) before forwarding with a separate worker credential. All six calls reported zero cached input tokens, including the repeats.

| Path | Ready s | First prompt | First predicted | First visible | First end | Repeat visible | Repeat end |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Stock | 137.54 | 207.96 | 69.35 | 211.68 | 301.86 | 210.67 | 300.67 |
| Direct overlay | 134.77 | 212.77 | 79.27 | 217.44 | 317.56 | 212.14 | 307.67 |
| Product | 135.28 | 201.71 | 70.24 | 206.14 | 297.34 | 211.05 | 302.98 |

These single launches motivated [separate startup and serving comparisons](validation.md). They cannot identify gateway overhead or establish a speedup. The later [single-change experiment](../research/build_control.py) tested removing the [CLI trace provider](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/cli/src/main.rs#L386) with a closed collector endpoint. [Two CPU trials](validation.md#repeat-on-a-second-cpu-host) found earlier first events for JSON and tool arguments without any increase in task credit. The default scheduler remains upstream.

## Interruption

The first request above ran to completion. For an interrupted request the [generation bridge](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/engine.rs#L53-L81) observes receiver closure. The [scheduler owner](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/scheduler/src/owner.rs#L1899-L1917) routes a cancellation wake to the corresponding request. A client disconnect alone cannot prove that pages are physically reusable. Run the [mixed protocol check](REPLAY.md#live-mixed-workload-and-cancellation) for output continuity and the [CPU probe](REPLAY.md#numerical-cpu-probe) for an independent fresh-context comparison of tokens and logits.
