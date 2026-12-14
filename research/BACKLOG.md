# Can a pending request still meet its target?

The [one-permit observation](../docs/validation.md#active-requests) exposed waits above 20 seconds on requests with a 12-second target. Some work was already late before it could run. Test one change at the gateway. Never discard work or preempt the current request.

## Fixed-service replay

Use the 12 eligible cold and warm serial phases in [the original two-conversation study](../evidence/serving/slots.jsonl) with prompt reuse disabled and one permit. Every response was correct. Verify the source digest, workload, usage, order and original deadline grades. Reconstruct each service demand from successive client completion times, including the first interval from the scheduled origin. Compare each inferred start to the observed dispatch plus gateway delay. The maximum discrepancy was 2.61 ms. This approximation includes network and shutdown effects within a request. It cannot model how another arrival order could change the worker or answers.

Hold the first active request fixed. The second wave has already been dispatched when it finishes. Keep the logged FIFO order on ties. The first control is unchanged FIFO. The second orders pending work by the original absolute target. The candidate allows the first pending, still-timely candidate to pass a block of already-late requests once. After a bypass the oldest pending request must run next, even if newer arrivals could also meet their targets. If all pending requests are late or the head still has time, keep FIFO. The rule uses no text, prediction or expected answer. The fourth row below enumerates all 5,040 suffix orders on each burst with foreknowledge of durations and breaks ties toward preserving timely answers.

| Simulation | Cold on time, of 48 | Warm on time, of 48 | Newly timely | Newly late | Worst cold delay beyond target |
| --- | ---: | ---: | ---: | ---: | ---: |
| FIFO | 20 | 27 | 0 | 0 | 11.98 s |
| Deadline | 30 | 28 | 27 | 16 | 6.43 s |
| One bypass | 24 | 28 | 5 | 0 | 12.43 s |
| Best with exact future times | 36 | 36 | 28 | 3 | 11.98 s |

This is a [simulation on earlier measurements](../evidence/queue-replay.json). When all demands were multiplied by 0.75, 1.25 or 2, the candidate tied FIFO in every condition. Fixed service times explain why the candidate cannot displace a timely job in this replay. Moving the first still-live candidate to the front of an expired block delays only already-late requests. The same total work finishes before the next unaffected request. With variable execution, caches, multiple slots or cancellation this argument may fail. The earlier queue experiment used a shorter observation limit and some requests timed out. These records cannot fill in those missing durations.

## Two prospective CPU jobs

Freeze the [runner and grader](backlog_live.py) before exactly two independent draws in separate Linux jobs. Keep all observations. Use the hash-verified Reflow 4B CPU worker and Q4_K_M model from the [sampling control](SAMPLING.md), 4,096 context, one planned conversation, one active permit and eight pending places. This differs from the two planned conversations in the simulation. Require the worker to report one group place and capacity. Use automatic CPU threads, greedy generation, prefill 256 and no prefix reuse. Calibrate once with the two-second search setting. Launch each trial with a verified private copy of the same kernel snapshot. Require three fresh reference, partial-prefill interruption and decode interruption triplets before drawing. Enforce identical follow-up content and usage. Record setup separately.

Use six new mixed eight-request bursts per job with a new prefix. Reconstruct each wire hash and offered arrival. Within each burst, submit a long text, JSON, required tool and short text task in random order at offsets of 0, 20, 40 and 60 ms. Repeat the mix with new questions 300 ms after the first wave starts. Make all three policies see the same schedule. Each policy occupies each launch position twice and every permutation occurs once. Start after readiness and repeat warm on that process. Record every scheduled arrival including rejects, missed responses, startup failures and deadlines. Observe beyond the 12-second text and JSON and 18-second tool targets, up to 180 seconds. Send the remaining target at dispatch. Charge all dispatch, queue and observation delays from scheduled arrival. The gateway cannot observe the client's exact send time.

The experiment records every gate entry, selection, grant and release. Reconstruct the schedule and match body hashes, remaining targets and returned queue headers. Require the intended entry order, arrivals within 50 ms, a fully drained queue with no cancellation count change and a returned permit. Keep arrival violations in the denominator at zero phase credit. Retain the original 6 GiB group RSS, 250 ms monitoring gap and 50 ms p99 host overshoot limits. Check that the observed timer quantiles span the duration. Use three memory censuses and sample the entire launch. Record end-to-end time, tardiness, client and gateway delays, native progress intervals, first event, throughput and resources. No claim about the instant device storage became reusable follows from a client event.

For each phase and job compare the candidate to both controls. Require strictly positive lower bounds for the paired 95% interval from 4,000 whole-burst resamples and the exact 97.5% interval over all 46,656 ordered resamples. Require every observation complete and eligible, no lost correct or credited answers, matching token and cache counts and output hashes, and consistent interruption references. A failure blocks deployment. A pass permits independent evaluation of an application policy. It cannot establish a native worker gain, recommendation advantage or GPU result. No product change or deployment follows automatically.

## Checks added before drawing

Verify the one required worker hash before downloading the model. On a build-cache miss, extract the same binary from the verified Ubuntu package, checking the DEB digest and binary separately. Preserve any failed preparation.

The gateway and client use the same host clock. Require the backend time to first token to fit before the first visible event measured from the grant. Require prompt plus prediction time to fit before completion, again from the grant. Allow 0.01 ms for timing precision. A clock contradiction cannot support a result.

Keep every raw credit and loss. For each candidate comparison also require the effect to survive a stricter check. Count a gain only after a real bypass, at or after the first differing grant, with an earlier position in the service order. Require both answers correct. Move both times toward their respective deadlines by one millisecond plus the largest absolute discrepancy in dispatch delay, entry, queueing instant or effective target across matched arrivals in that burst. Both classifications must survive. Subtract every lost credit. Require the same positive lower limits on both intervals for these differences. This is a sensitivity check on attribution. A different order can also affect other work.

```sh
python3 -m research.backlog
python3 -m unittest tests.test_backlog
```
