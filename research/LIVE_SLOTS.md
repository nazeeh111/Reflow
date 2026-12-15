# Cancel one request while another is still running

The [serial handler checks](../docs/native-api.md) do not prove that any other stream was active. Check the same local Apple CPU worker with two live slots. Use the same licensed Qwen3 0.6B Q4_K_M file, 4,096 tokens per slot, prefill 512 and one decoding and four prompt threads. Keep the worker's default buffer and prompt settings. This is a correctness control on known tasks, with no speed comparison.

The [test executable](live_slots.cpp) links the portable server's own archives. The two readers have separate request, stream and cancellation state. One thread owns both readers and one server event loop owns inference. No TCP listener, gateway, account or unrelated traffic participates. The [recorder](live_slots.py) opens the first reader on a count-to-100 request and waits for two visible text deltas. It opens the second reader on a request for the ordered numbers 1 through 8. After a visible delta there, close only the first reader. Immediately submit a request for the digit 6 on that reader. Drain the new reply, then drain the surviving stream.

Require the native log to establish that both tasks occupied separate slots at cancellation, the first slot was released, and the new task actually acquired that slot before the survivor finished. Do not infer overlap from the order in which the client consumed the streams. Require the engine to release every slot. Missing evidence, cancellation of another task or a stale slot invalidates the check.

Rotate all three APIs through the interrupted position in three rounds. Each group also launches two fresh workers for the exact surviving and follow-up requests. Alternate the reference order. Record 27 launches with 45 requests, including nine interruptions. Compare the full decoded text and calls by SHA-256, then score numeric correctness separately. Retain only small numerical answers and hashes. Equality of these answers cannot certify every logit, physical reclamation or device behavior.

Require all nine interruption controls and all 36 completed answers. Give a reply at most 90 seconds from submission, including readiness for the single-request references. Stop crediting over the cumulative child RSS high-water limit of 2 GiB or a per-process 50 ms host timer p99 overshoot of 50 ms. Preserve all ineligible processes and stop on a recording failure. These live pairs exercise two simultaneous requests and do not fill both contexts. They cannot guarantee capacity for long inputs.

Use an existing trusted native build as described in [the runtime guide](../runtime/README.md). The private home below must contain the licensed file imported as `q4local`. The link and ledger paths must be new.

```sh
python3 -m tools.build_portable_routes work/live-client --live-slots
python3 -m research.live_slots work/live.jsonl --home work/profile --probe work/live-client/live-slots
python3 -m research.live_slots work/live.jsonl
python3 -m unittest tests.test_live_slots
```

## Retain the startup failure

The [first attempt](../evidence/mac/native/live-slots-startup.jsonl) at [2af617d](https://github.com/nazeeh111/Reflow/commit/2af617d406b611ac8c9a3b6e233419dd76a5708c) stopped before the first ready message. The [selected source locations](../evidence/mac/native/live-slots-startup-frames.json) from the private traceback place the timeout at the [readiness check](https://github.com/nazeeh111/Reflow/blob/2af617d406b611ac8c9a3b6e233419dd76a5708c/research/live_slots.py#L187) inside a [read with a 180-second limit](https://github.com/nazeeh111/Reflow/blob/2af617d406b611ac8c9a3b6e233419dd76a5708c/research/portable_routes.py#L34-L39). The actual time spent waiting was not recorded. None of the 45 operations could be verified. In a separate 36-launch handler check on this machine, one launch took 170 seconds.

Keep that attempt. For one follow-up at the same settings, wait up to 900 seconds for a frame to begin, then apply the existing 180-second frame reader. Permit 120 seconds for process shutdown. These are observation limits under high host load. Every productive response still has a 90-second budget. Keep the same request order, grading, memory checks and worker hash. A failure or a slow start must remain in the results.

## Recovery after an external interruption

The [second attempt](../evidence/mac/native/live-slots-interrupted.jsonl) used [c028e5f](https://github.com/nazeeh111/Reflow/tree/c028e5fe3e040e134c7df4f9a8a1396aff08f0ae). Its controller session ended with only the first 15 process records durable. The file has no final identity check. Those records cover five complete groups, with five observed interruptions, reuse of all five released slots and 20 correct replies. All 20 were late. Six of the 15 recorded readiness intervals exceeded 180 seconds. Maximum process p99 host wake delay reached 115.14 ms. Twenty more operations have no result. The [recount](../tests/test_live_slots.py) checks this prefix and requires the whole-run grader to reject it.

Record any full recovery separately, on another clean checkout of the same revision. Keep the workload order, observation limits, release criteria and binary unchanged. Start at the first group so the child RSS high-water mark and final identity check cover the whole run. Never splice results across controllers or use a completed recovery to credit the earlier attempts.
