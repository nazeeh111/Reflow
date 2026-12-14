# Is the missing Linux lookup reproducible?

[The second rehearsal](qualification.md#second-full-rehearsal) saw three Ubuntu failures on a task that the [same package passed earlier](qualification.md#retesting-the-windows-and-ubuntu-installers). The 0.8B CPU worker returned the first lookup and omitted the second on all three protocols. The earlier logs do not establish which CPU, tuning choices or cache state caused this variation.

**Keep the existing Linux setting on this evidence.** Two [follow-up panels](https://github.com/nazeeh111/Reflow/actions/runs/49267666907) used the same installed file and compared the [repeated-call instruction](repeat.md) with the Linux default. All 312 request pairs returned complete streams within budget. The original setting omitted one second argument on each of the three APIs, all for the same `fetch_entry` question. The instruction recovered those calls. Neither confidence interval excluded zero. This failed the [predeclared decision](../research/REPEAT_CALLS.md#independent-linux-application-check) for a compatibility change or a gain.

| Panel | Correct two-call requests, of 72 per arm | Exact 97.5% credit change per round | All primary correct, of 144 | Two-call p95 s | Peak RSS GB | Worst p99 wake ms |
| --- | --- | --- | --- | --- | ---: | ---: |
| [A](https://github.com/nazeeh111/Reflow/actions/runs/49267666907/job/151578992000) | 72 → 72 | [0, 0] | 144 → 144 | 2.448 → 2.521 | 1.589 | 1.91 |
| [B](https://github.com/nazeeh111/Reflow/actions/runs/49267666907/job/151578992032) | 69 → 72 | [0, 1] | 141 → 144 | 2.474 → 2.509 | 1.614 | 2.12 |

Both jobs used four virtual CPUs on an Intel Xeon 6975P-C. There is no second CPU type here. Each started from a fresh installation of build 49253353727, checked the DEB and worker digests, and required the gateway hint to be off. After startup (177.18 and 174.97 seconds respectively), each sent 12 paired rounds alternating treatment order. The 60-second deadline included queueing. All 26 primary and transfer rounds across both jobs met the 3 GiB, 500 ms memory sampling gap and 50 ms wake-delay bounds. There were no late, rejected or missing responses. Both arms scored 12/12 on each additional transfer round. All requested singles and triples passed. There were no losses of correct or timely answers. One missed question on three APIs is one round difference, not three independent draws.

The original 4 then 7 probe was excluded from the new argument draw. Unlike the original rehearsal, each diagnostic put 144 extra offers before interruption and 168 more before the mixed checks. Kernel and prompt state could differ. The failed launch took 63.08 seconds to become ready, compared with 172.55 seconds in the first x64 pass. This timing difference alone cannot identify a cause. The installed command and two follow-up rounds checked it after the study. The baseline passed all 36 mixed checks and six separate interrupted-stream controls on each host. The original failing host is no longer available for inspection. This is an installation diagnostic with ordinary host networking and no real tool execution. It supplies no release attestation.

[Draw and installer checks](../evidence/qualification/linux-calls.json) · [A records](../evidence/serving/repeat-linux-a.jsonl) · [A distributions](../evidence/serving/repeat-linux-a-summary.json) · [B records](../evidence/serving/repeat-linux-b.jsonl) · [B distributions](../evidence/serving/repeat-linux-b-summary.json)

```sh
python3 -m research.linux_calls evidence/serving/repeat-linux-a.jsonl evidence/serving/repeat-linux-b.jsonl
```

## Fresh installation before the next diagnostic

The [host check](../.github/workflows/desktop.yml) fixes four independent Ubuntu 24.04 x86-64 assignments before collecting results. Each starts with the failed package and its original verifier from 6662d776. Test the original installed sequence with no added prompts. Keep the release order, including three mixed rounds on each worker and the same six phase interruptions. Record failures and unreached work before any new diagnostic. Record the CPU model, available logical CPUs and kernel file inventory after shutdown. Preserve all four assignments regardless of which processor the runner provides. Each assignment is diagnostic only. A later release candidate still requires its own complete main-branch build, full rehearsal, three successful rounds on each worker, interruption controls, live desktops and final artifact verification.

Then start separate [loopback-only checks](../research/linux_startup.py) on the same machine with the installed 0.8B worker and a byte-matched gateway. Cross the automatic worker setting and a cap of two CPU workers with an empty tuning directory and a second launch reusing that directory. Reverse the order of the worker settings on alternating assignments. Only the separate diagnostic uses a tuning trace. Record the trace's explicit counts and hashes of kernel choices when available. The OS thread count includes other threads. Treat unknown worker counts as unknown.

Each of four launches issues 36 requests before and 36 after six separately verified interruptions. Compare the worker directly and through the authenticated gateway, alternating order. Use both ordinary prompt caching and unique partitions. Keep the two earlier failures, 4 then 7 and 80 then 10, and add a fresh third question per host. Test all three APIs. Calls are synthetic, neither executed nor repaired. Compare deltas within hosts, preserve every failure and leave synchronization effects unclaimed. This diagnostic cannot authorize a change to the repeated-call instruction or demonstrate a speedup.

The [four recorded outcomes](startup-hosts.md) include two failed installations and the direct Messages probe error.
