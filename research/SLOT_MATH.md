# Isolate cancellation from batch shape

The [Apple handler experiment](../docs/native-api.md#can-a-cancelled-slot-be-reused-while-another-request-is-live) matched the decoded answers of surviving and replacement requests. The [earlier default-buffer control](../docs/native-arm.md) found that matched greedy tokens can hide different numerical predictions. Test three separate explanations. Does a cancellation change output at the same batch shape? Does an isolated fresh reference differ? Does splitting a prompt at the cached boundary reproduce the effect of reuse?

## Fixed inputs and order

Use the same Apple Silicon machine, 14 static archive digests, model and executable manifest as the [handler probe](../evidence/mac/native/live-slots-link.json). Keep CPU, default packing, zero GPU layers, two 4,096-token slots, 512 batch and microbatch tokens, one decode thread and four prefill threads. Generate the [client](slot_context.cpp.in) with the pinned [CPU probe](cpu_probe.cpp) batch loop. Initialize a server context using the application command and verify the actual sizes and threads. Exercise its underlying context synchronously on the loading thread before starting any server loop. This omits HTTP, chat templates, the handler scheduler and network costs. The small known continuations are numerical controls. They cannot measure general model quality or throughput.

Run three rounds of six fresh processes. In round one use cancellation, normal completion, isolated X, isolated Y, isolated Z, split Z. Reverse the order in round two and repeat round one in round three. Use the [same three six-token prompts](slot_math.py) each time. Keep the first recording and all non-matches. Stop on missing records, wrong batch sizes, unexpected output positions, non-finite logits, premature end-of-generation or a changed identity. A startup-only check can load the instrument before measurement without issuing requests. Record any failure separately.

## Matched controls

1. Evaluate X and Y together. Commit a generated token on each. In the first arm cancel X and require its positions to clear while Y retains all seven positions. In the second arm finish X normally and retain both sequences. Evaluate Y's third prediction alone. Finish Y in both arms.
2. Replay X after clearing it. Enable a prefix lookup on the cancelled slot and require no hit. On the normal completion path discard the previous sequence at admission. Require the same six-token prefill and one subsequent decode position on each. Finish X. Reuse its exact three-token prefix for Z and generate two predictions.
3. Discard Z and prefill exactly two positions of Z without output. Cancel in the first arm, end normally in the second. Clear before reuse in both arms. Require the cancelled sequence to hit zero cached positions and compare two predictions from the complete new Z.
4. Recompute two predictions of X, three of Y and two of Z in separate fresh processes. Also run Z alone split at three tokens, so that the suffix batch has the same width as after the X prefix hit. The isolated first three positions have a different production history.

## Decision

Within each round compare eleven outputs from cancellation with normal completion and independently with fresh references. Compare the two reused predictions with split Z. Compare the cancellation trajectories with round one. Count greedy token equality separately from full records including a finite top logit, a token-piece digest and a 64-bit fingerprint over the complete logit vector. The fingerprint can collide. A single difference vetoes numerical equivalence. Do not change the application, enable a new optimization or grant performance credit from these controls. An exact same-shape result cannot certify a different batch policy.

Record sequence high positions after the operation and the process resident size immediately before and after. These are logical and host-process observations. They cannot establish physical device reclamation. Credit zero free bytes. No tasks or time budgets from a different study can be transferred to this one.

On an Apple Silicon machine with the verified build and licensed model described in the [handler protocol](LIVE_SLOTS.md), use new private output paths.

```sh
python3 -m tools.build_portable_routes work/math --slot-math
python3 -m research.slot_math work/math.jsonl --home work/profile --probe work/math/slot-math
python3 -m research.slot_math work/math.jsonl
python3 -m unittest tests.test_slot_math
```
