# Four fresh installations of the same Ubuntu file

The [four-host diagnostic](https://github.com/nazeeh111/Reflow/actions/runs/49273699702) failed. The two hosted AMD machines returned the first lookup alone on all three APIs. Both hosted Intel machines completed both lookups in the original mixed test. All four missed a second call on another question in the separate probes. These are machine-level observations. Neither the CPU model nor a runtime change has been established as the cause.

[Predeclared setup](linux-calls.md#fresh-installation-before-the-next-diagnostic) · [Original installation outcomes](../evidence/qualification/linux-startup.json) · [Collector at a427de6](https://github.com/nazeeh111/Reflow/blob/a427de6c63e009e4cb4b1a7a6b07fe17e1844ab8/research/linux_startup.py) · [Offline grader](../research/linux_startup.py)

## Before the first added request

All four assignments used the same Ubuntu 24.04 DEB from build 49253353727. Each reported four logical CPUs and used the automatic CPU setting. The first 36 portable 0.6B checks succeeded on each. All four 0.8B Magnitude sessions passed their six extra interruption checks before the first mixed round. No extra diagnostic prompts preceded these checks.

| Job | CPU | Magnitude ready, s | Mixed passed | Failed | Unreached |
| --- | --- | ---: | ---: | ---: | ---: |
| [1](https://github.com/nazeeh111/Reflow/actions/runs/49273699702/job/151598243197) | AMD EPYC 9V45 | 63.47 | 45 | 3 | 60 |
| [2](https://github.com/nazeeh111/Reflow/actions/runs/49273699702/job/151598243563) | AMD EPYC 9V45 | 66.50 | 45 | 3 | 60 |
| [3](https://github.com/nazeeh111/Reflow/actions/runs/49273699702/job/151598243439) | Intel Xeon 6975P-C | 171.15 | 108 | 0 | 0 |
| [4](https://github.com/nazeeh111/Reflow/actions/runs/49273699702/job/151598243557) | Intel Xeon 6973P-C | 194.25 | 108 | 0 | 0 |

The original suite attempted 312 of 432 checks. It passed 306 and failed six on the same two-call task. Each Intel job also reached 12 live desktop checks with three cancellations and verified undo. On that old package, all three calibration responses per desktop had unexpected text. The [supplemental structured check](qualification.md#why-did-the-06b-calibration-show-no-time) was absent. Neither AMD job reached this desktop step.

## Separate worker and gateway probes

The probe used a new profile on each host with only loopback networking. Of 1,152 requests, 480 returned both requested calls in order and 480 returned the first call alone. **The remaining 192 received HTTP 404.** The probe sent direct Messages requests to the public gateway route `/v1/messages`. [Magnitude's native route](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/engine/serving/src/lib.rs#L136) includes the `/anthropic` prefix. The gateway already used it. The direct failures are counted here as rejected attempts and give no evidence about the model. A completed job alone would have missed this error. A [separate rerun protocol](../research/HOST_CALLS.md) requires the native route and all responses.

| Raw data | 4 then 7 | 80 then 10 | New pair | Direct 404 | p99 all attempts, s | p99 gateway wait, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [1](../evidence/serving/startup-host-a.jsonl) | 0/80 | 0/80 | 80/80 | 48 | 2.18 | 0.281 |
| [2](../evidence/serving/startup-host-b.jsonl) | 0/80 | 0/80 | 80/80 | 48 | 2.33 | 0.304 |
| [3](../evidence/serving/startup-host-c.jsonl) | 80/80 | 0/80 | 80/80 | 48 | 2.79 | 0.282 |
| [4](../evidence/serving/startup-host-d.jsonl) | 80/80 | 0/80 | 80/80 | 48 | 2.97 | 0.335 |

The fractions use completed streams only. The new pair was drawn once per host. Repetition on the same prompts cannot establish generalization. Direct Chat and Responses, and all three gateway APIs, gave the same call outcomes within each host. The four settings per host crossed automatic threads and a two-thread cap with fresh and retained tuning. Neither the cap, tuning reuse, prompt partitions nor the interruption boundary changed those outcomes. All 96 interruption controls gave matching responses and token counts. No 60-second deadline expired.

Every trace reported two units and the same digest for 87 final choices. Process thread counts changed from 20 to 18 with the cap. Neither observation establishes equivalent numerical execution. Fresh readiness ranged from 58.60 to 215.92 seconds and retained readiness from 3.01 to 4.26 seconds. The host comparison measured no GPU and did not monitor the resource thresholds needed for a serving gain.

```sh
for host in a b c d
do
    python3 -m research.linux_startup "evidence/serving/startup-host-$host.jsonl"
done
python3 -m unittest tests.test_linux_startup
```

The [six-host comparison](host-calls.md) repeated the installation check on six more assignments. All 864 native and gateway probes reached their intended routes.
