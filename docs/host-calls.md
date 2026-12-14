# Six installations and a second-call failure

**Keep the original Ubuntu check failed.** Three of six jobs passed. The other three returned only the first of two requested lookups on Chat Completions, Responses and Messages. A short instruction helped on both machines named in the [prior plan](../research/HOST_CALLS.md). It still missed over 90% of the one-digit `read_item` pairs on those machines. This test does not qualify a Linux-wide default.

[All six jobs](https://github.com/nazeeh111/Reflow/actions/runs/49279542249) · [Original outcomes and assignments](../evidence/qualification/linux-panels.json) · [Collector at 9520b8f](https://github.com/nazeeh111/Reflow/blob/9520b8f52c85b6ccd16080866b4a15809704f8b7/research/host_calls.py)

## What was installed

Each four-vCPU Ubuntu 24.04 runner first exercised the unchanged [DEB from build 49253353727](https://github.com/nazeeh111/Reflow/actions/runs/49253353727). Of 648 scheduled calls, **459 passed, nine failed and 180 were never reached**. Each failed job stopped after 45 passed checks and three failures. All 36 first-launch interruptions produced the same answers and token counts as their own references. No subsequent check replaces an installer outcome.

## What the instruction changed

On the same six hosts, a new profile used the installed Magnitude worker with Qwen3.5 0.8B Q4_K_M, context 4,096, one slot, prefill 256 and automatic threads. Each row compares the original request with the same request preceded by the [instruction used on Mac and Windows](repeat.md). The different prompt is a change in tool guidance. It precludes a serving speed comparison.

The primary measure is correct two-call answers per 72 offers per arm. Each row shows the 97.5% interval for the change per round of six such offers. All correct answers finished within 60 seconds and met the resource limits. The three APIs share the same questions. Resampling keeps their results together by round.

| Job and data | CPU | Installed passed / attempted | Two calls, original → hint | Change per round | All 144, original → hint | Transfer, of 12 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [1](../evidence/serving/host-calls-a.jsonl) | Xeon 6975P-C | 108/108 | 36 → 39 | [0, 1] | 108 → 111 | 12 → 12 |
| [2](../evidence/serving/host-calls-b.jsonl) | Xeon Platinum 8573C | 108/108 | 33 → 45 | [0.25, 2] | 105 → 117 | 9 → 12 |
| [3](../evidence/serving/host-calls-c.jsonl) | Xeon 6975P-C | 108/108 | 36 → 36 | [0, 0] | 108 → 108 | 12 → 12 |
| [4](../evidence/serving/host-calls-d.jsonl) | EPYC 9V45 | 45/48 | 18 → 39 | [0.5, 3] | 90 → 111 | 12 → 12 |
| [5](../evidence/serving/host-calls-e.jsonl) | EPYC 9V45 | 45/48 | 15 → 36 | [0.75, 2.75] | 87 → 108 | 12 → 12 |
| [6](../evidence/serving/host-calls-f.jsonl) | EPYC 9V74 | 45/48 | 30 → 42 | [0, 2.25] | 102 → 114 | 12 → 12 |

The two 9V45 assignments each recovered 21 answers and lost none. The paired 95% intervals were [0.75, 2.75] and [1, 2.5]. Both assignments passed the separate eligibility checks. Together they still missed 66 of 72 one-digit `read_item` pairs with the instruction. The other four assignments were controls. The 9V74 result includes zero, so there is insufficient evidence to extend the rule to it. A processor name alone gives no explanation for the difference.

No offer in the 1,872 paired requests or the 864 separate route probes was rejected, late or incomplete. An incorrect answer with a complete stream still failed. The largest sampled descendant RSS across paired rounds was 1,521 MiB rounded. The highest round p99 host wake delay was 2.48 ms. Original and hinted p95 completion times for the 144 main offers ranged from 2.91 to 6.89 seconds and 2.97 to 7.05 seconds, respectively. Per-host summaries include setup time and queue delay. These are CPU measurements and say nothing about VRAM.

## Check the original misses separately

Each new probe worker received 72 original requests and 72 with the instruction. Every hinted response contained both calls in order. Original requests passed 48/72 on each Intel host and 24/72 on each AMD host. The probes used the fixed [native Messages path](startup-hosts.md#separate-worker-and-gateway-probes) and covered both cache settings and both sides of the interruption checks. All 72 additional interruptions matched their references. These probes can veto a choice, but contribute no credit to the primary result. The [earlier 192 route failures](startup-hosts.md) remain in their original study.

```sh
python3 -m research.host_calls --manifest evidence/qualification/linux-panels.json evidence/serving/host-calls-?.jsonl
python3 -m unittest tests.test_host_calls
```

In [two later development runs](../research/HOST_CALLS.md#pilot-readback), two different instructions recovered every answer on sixteen known questions. The shorter instruction was selected for a [separate trial](../research/HOST_CALLS.md#test-new-inputs-before-changing-the-application) against both earlier conditions. The original 9V45 rule and the failed installer check remain separate.
