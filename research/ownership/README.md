# When can another launch use this memory?

Two clients share a four-unit allocation. Either can leave first. Device work may complete before or after their departures. The protected [TLA+ model](Ownership.tla) has 50 distinct reachable states. The [checked job](https://github.com/nazeeh111/Reflow/actions/runs/49016639998/job/150768214321) found no invariant failure or deadlock. Each of seven single changes to the rules produced the expected violation. [Machine-readable results](../../evidence/simulation/ownership.json) include the checker and input digests.

```mermaid
stateDiagram-v2
    [*] --> Held
    Held --> Pending: Both owners retired and device complete
    Pending --> Idle: Allocator confirms four units returned
    Idle --> Ordinary: Capture would invade the reserve
    Idle --> Test: Peak fits alongside the reserve
    Test --> Checked: Compare to a fresh result
    Checked --> Ordinary: Mismatch or moved storage
    Checked --> Replay: Result matches and addresses remain current
    Ordinary --> [*]
    Replay --> [*]
```

The chart groups cancellations, individual reference drops and device completion into **Held**. A change of allocation epoch can happen inside **Checked**. Final self-loops are omitted. Dropping a reference never credits physical space by itself. Ordinary execution means abandoning this accelerated path and starting from valid state.

## Shortest counterexamples in the deliberately broken versions

Each row names the final unsafe action. For compactness, **drain** below is the recorded five-step prefix of stopping both clients, forgetting both owners and observing device completion. **Return** means the next two steps, release and observe. Steps are numbered from one after the initial state.

| Change | Rule violated | Path |
| --- | --- | --- |
| Forget a live owner | LiveHasBacking | 1. Forget |
| Ignore the second owner | SafeRelease | 1–2. Stop both, 3. forget one, 4. fence, 5. release |
| Ignore the active device launch | SafeRelease | 1–2. Stop both, 3–4. forget both, 5. release |
| Credit a pending release | ObservedReturn | 1–5. Drain, 6. release |
| Count retained bytes alone | PeakFits | 1–5. Drain, 6–7. return, 8. capture |
| Replay after a numerical mismatch | ValidReplay | 1–5. Drain, 6–7. return, 8. capture, 9. compare, 10. dispatch |
| Reuse a stale address epoch | ValidReplay | 1–5. Drain, 6–7. return, 8. capture, 9. compare, 10. relocate, 11. dispatch |

[Python boundary tests](../../tests/test_ownership.py) enumerate all 36 initial combinations of owners, outstanding work and spare capacity. They exercise the corresponding guards in [the research evaluator](../control.py), including the post-release observation, capture peak, allocation epoch and numerical quarantine. The model assumes a reliable device fence, one physical allocation, one potential graph and a correct equality check. It cannot verify CUDA driver behavior, actual memory return, real logits or an entire concurrent runtime.

## Reproduce offline

Obtain the [TLA+ 1.7.4 tools](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4) from the publisher. Put the jar in the ignored work directory. With Python 3.11+ and Java available, run the following at the repository root. The script checks the pinned jar hash, uses a fresh directory for each bounded run and requires each negative control to fail on the named rule. It never invokes a release worker.

```sh
python3 -m tools.check_ownership work/tla2tools.jar
python3 -m unittest tests.test_ownership tests.test_control
```

The [workflow](../../.github/workflows/ownership.yml) runs the same check. The diagram above is a manually grouped view of the protected transitions. The counterexamples come from TLC.
