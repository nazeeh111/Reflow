# Two calls with a zero or a repeated argument

The Linux CPU instruction **Separate** earned 360 timely answers in 360 attempts. Repeat earned 288. The original request earned 180. This qualifies an installation check on the tested profile. It measures instruction quality. It gives no evidence of a change in serving speed, general coding accuracy or GPU performance.

[Protocol frozen before dispatch](https://github.com/nazeeh111/Reflow/blob/891ca9226513ce97a8faf286902616a22c1c3d9d/research/HOST_CALLS.md#follow-up-on-zero-and-duplicate-arguments) · [Job A](https://github.com/nazeeh111/Reflow/actions/runs/49397720823/job/152038761801) · [Job B](https://github.com/nazeeh111/Reflow/actions/runs/49397739908/job/152038832609) · [Archive verification](https://github.com/nazeeh111/Reflow/actions/runs/49410365295/job/152083659915) · [Receipts](../evidence/qualification/guidance-records.json) · [Decision](../evidence/qualification/guidance-decision.json)

## What changed

The [earlier trial](hint-check.md) was inconclusive against Repeat. After the [six-host study](host-calls.md) the only unused ordered `read_item` digit pairs contained a zero, a repeated argument or both. The new test used all 28 across the two original Linux jobs. This targeted follow-up cannot retest the earlier 72 distinct positive pairs or change the earlier decision.

Each job used one disconnected, unprivileged Magnitude worker, Qwen3.5 0.8B Q4_K_M, 4,096 tokens, one slot, prefill 256, default threads and a two-second kernel search budget. No automatic extra hint was active. In balanced order, the collector sent the original request, the Repeat instruction and this system instruction.

> Each call handles one input. Return all required function calls in order in this response.

The collector excluded 817 earlier function and argument tuples before drawing 54 new ones per job. Each question appeared on Chat Completions, Responses and Anthropic Messages. The primary comparison had 12 whole rounds of six two-call requests. Unique cache partitions isolated the primary requests. The remaining probes tested single and triple calls, transfer to other wording, earlier failures and four additional digit pairs. Those probes can disqualify a change and contribute no primary credit.

## Observations

Each row has 180 offers. The first two columns with counts form the primary endpoint. The transfer and earlier failure columns are separate controls. Times in seconds include dispatch delay and waiting, with a 60-second deadline. Queue p95 is in milliseconds.

| Host and condition | read_item / 36 | fetch_entry / 36 | One or three / 72 | Transfer / 12 | Earlier / 18 | Extra / 6 | All / 180 | p95 / p99 s | Queue p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [A](../evidence/serving/guidance-a.jsonl) original | 0 | 0 | 72 | 9 | 6 | 0 | 87 | 8.969 / 9.025 | 0.244 |
| A Repeat | 18 | 33 | 72 | 12 | 18 | 6 | 159 | 9.140 / 9.196 | 0.250 |
| A Separate | 36 | 36 | 72 | 12 | 18 | 6 | 180 | 9.140 / 9.196 | 0.260 |
| [B](../evidence/serving/guidance-b.jsonl) original | 0 | 6 | 72 | 9 | 6 | 0 | 93 | 7.382 / 7.493 | 0.281 |
| B Repeat | 9 | 24 | 72 | 12 | 12 | 0 | 129 | 7.501 / 7.724 | 0.304 |
| B Separate | 36 | 36 | 72 | 12 | 18 | 6 | 180 | 7.516 / 7.647 | 0.276 |

The change in timely answers per six primary requests was positive in both paired intervals on each job. The intervals resample whole rounds, keeping API siblings together. The two endpoints below describe the combined primary comparison. They do not establish separate effects for each function.

| Separate compared with | A 95% | A 97.5% | B 95% | B 97.5% |
| --- | ---: | ---: | ---: | ---: |
| Original | [6, 6] | [6, 6] | [4.75, 6] | [4.75, 6] |
| Repeat | [0.75, 2.75] | [0.5, 3] | [2, 4.5] | [1.75, 4.75] |

All 1,080 offers completed by deadline. No request was rejected. No invalid call IDs, lost correct answers, lost credits or ineligible windows affected the decision. Each of 12 interruption checks matched its reference. The two references agreed on token counts and output digest.

Both jobs had four virtual CPUs. [A on EPYC 7763](../evidence/serving/guidance-a-summary.json) took 85.91 s to start and 3,505.41 s overall from launch. Peak sampled tree RSS reached 1,550 MiB, with worst p99 host wake delay 7.45 ms. [B on Xeon Platinum 8573C](../evidence/serving/guidance-b-summary.json) took 159.57 s to start and 2,842.74 s overall. It reached 1,545 MiB and 5.62 ms. The runs do not estimate tuning payback.

## Use the tested profile

With the verified Linux installer and licensed catalog file, run the following command.

```sh
reflow serve qwen35-08b --context 4096 --concurrency 1 --prefill 256 --tuning-seconds 2
```

The additional instruction requires the [exact worker and weights](../reflow/guidance.py) and the tested CPU options. On Linux, **2 s tuning + tool hint** is available before download when the installed worker and plan match. Select it to use the same settings from the desktop. It starts off. A model, context, slot or worker selection change clears the choice. Ordinary startup leaves the tuning budget unset. The gateway only considers short single-turn streams of at most 1,024 bytes with a required single-integer function, zero temperature, disabled reasoning and the tested 128-token output limit. Caller instructions take precedence. Send `X-Reflow-Tool-Hint: off` to suppress the hint. The gateway never checks the requested answer or inserts a tool result.

The status field `tool_hint` identifies `separate`, `repeat` or null for the active session. The older `repeat_hint` boolean indicates whether any automatic instruction is enabled. The installed check requires the correct variant and worker, all three mixed rounds and matching output after interruptions.

## Regrade offline

```sh
python3 -m research.hint_check --manifest evidence/qualification/guidance.json evidence/serving/guidance-a.jsonl evidence/serving/guidance-b.jsonl
python3 -m unittest tests.test_qualification_records tests.test_repeat_hint tests.test_release
```

A [second archive check](https://github.com/nazeeh111/Reflow/actions/runs/49413875978) produced the same Git tree as the [first](https://github.com/nazeeh111/Reflow/actions/runs/49410365295). The offline readers pin the original receipt contents, including the archive digests and lengths. They cannot independently open a remote ZIP without network access.

Use the frozen revision for a new experimental baseline. A current service with the Linux instruction enabled will fail the collector's untreated-worker check.
