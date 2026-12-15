# Can a disconnected agent run Reflow's own planner?

**Three correct results in three attempts on a single ready worker.** The agent used its read-only shell to run the real CLI on an isolated copy of the fourteen Reflow Python files. In each attempt a fresh Codex profile made two local Responses requests, executed the requested planner command exactly once, and reported its KV estimate as an integer. No source files changed. All six API requests completed. None was cancelled or rejected.

[Protocol](../research/CODE.md#a-read-only-task-on-reflows-actual-source) · [Offline job](https://github.com/nazeeh111/Reflow/actions/runs/49263604393/job/151563562654) · [Source](https://github.com/nazeeh111/Reflow/tree/7dcebb3b68362e91ce4e5ec03be00fe43da1375d) · [Task records](../evidence/agent/codex-project.jsonl) · [Grade](../evidence/agent/codex-project-summary.json)

| Planner context | Requested slots | Expected and returned KV bytes | Task s | Budget s | Peak RSS, bytes | p99 wake ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2,877 | 1 | 37,748,736 | 28.439 | 90 | 4,387,082,240 | 1.87 |
| 1,331 | 2 | 37,748,736 | 29.295 | 60 | 4,884,291,584 | 2.01 |
| 4,849 | 4 | 239,075,328 | 21.882 | 60 | 5,249,155,072 | 2.43 |

The planner targeted the pinned 0.8B model without installing it in the task directory. The input context was drawn after the worker became ready. The separate check rounded each context up to a multiple of 256, then multiplied by 12,288 and the requested slot count. The first two combinations map to the same allocation. These estimates concern KV storage only. Neither the planner output nor reaching the right number proves that all the requests would fit in physical memory.

The serving worker used Qwen3.5 4B Q4_K_M with one active conversation, 32,768 context tokens, 256 prefill tokens and a two-second kernel search setting. Codex CLI 0.177.1 and the worker ran on four Ubuntu vCPUs on a Xeon 6973P-C. The runner prepared verified inputs online, then switched to an unprivileged process in a new Linux network namespace with only loopback and no external routes. Readiness took **199.876 seconds** separately. All three tasks shared this worker, its warm history and a 6 GiB process-tree RSS and 50 ms wake-delay limit. The sample gaps were under 65 ms. This is a narrow command and reporting task. There is no control arm or serving improvement claim.

The released record contains the source, command and reply digests, projected planner outputs, per-task counters and measurement summaries. It omits private CLI transcripts. The [grader](../research/project_check.py) checks the command arguments, actual planner identity and dimensions, command completion, final reply order, exact hash, local request count and resource limits. The 14-file manifest matches the Git tree at the recorded revision. Live verification fails unless all three answers earn deadline and resource credit. The [tests](../tests/test_project_check.py) also run the planner on a clean temporary profile. The earlier [file and coding failures](validation.md) remain part of the record.

```sh
python3 -m research.project_check evidence/agent/codex-project.jsonl
```

## Repeat on the installer candidate

A fresh [planner run](https://github.com/nazeeh111/Reflow/actions/runs/49421607665/job/152123209506) at [859dc08](https://github.com/nazeeh111/Reflow/tree/859dc08bb650f3d0fefe077ef7372000f845a7c8) matched all fourteen source files. Codex ran each command once and returned all three exact integers. **All three missed the deadline.** The original success and this failure belong to different draws on different CPUs. They are separate observations. They cannot measure a regression between revisions.

The four-vCPU EPYC 7763 job took 93.92 seconds to start its 4B CPU worker. This time was separate from the task budgets. Each attempt used a new read-only profile on the ready worker, with a 32,768-token context, one active slot and prefill of 256. All six local Responses calls completed. No request was canceled or rejected. All attempts passed the memory and responsiveness limits.

| Planner context | Requested slots | Expected and returned KV bytes | Task s | Budget s | Peak tree RSS bytes | p99 wake ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3,757 | 1 | 47,185,920 | 113.501 | 90 | 4,381,028,352 | 2.35 |
| 6,165 | 2 | 157,286,400 | 114.050 | 60 | 4,875,669,504 | 2.22 |
| 3,477 | 4 | 176,160,768 | 71.040 | 60 | 5,240,926,208 | 3.23 |

[Planner ledger](../evidence/agent/planner-recheck.jsonl) · [Scores](../evidence/agent/planner-recheck-summary.json) · [Archive verification](https://github.com/nazeeh111/Reflow/actions/runs/49430799497)

### Three independent file tasks

The three original smoke jobs on the same revision used independent input files, default task wording, the same pinned Codex CLI, the same Reflow worker and the same Qwen3.5 4B Q4_K_M file. Each client ran without external network interfaces. All 36 text, JSON, tool and cancellation probes passed. All nine cancellations were observed once each. Each agent read the required values and left the file unchanged. Two answers matched exactly. The third was wrong, so the three-pass reliability criterion failed.

| Job and record | CPU | Successful shell actions | Completed Responses calls | Correct | Task s |
| --- | --- | ---: | ---: | --- | ---: |
| [A](../evidence/agent/release-check-a.jsonl) | Xeon 6975P-C | 1 | 2 | Yes | 17.38 |
| [B](../evidence/agent/release-check-b.jsonl) | EPYC 9V45 | 1 | 2 | Yes | 24.67 |
| [C](../evidence/agent/release-check-c.jsonl) | Xeon 6975P-C | 6 | 9 | No | 69.26 |

[File-task archive verification](https://github.com/nazeeh111/Reflow/actions/runs/49429590786) · [Original job and archive identities](../evidence/qualification/release-agents.json)

```sh
python3 -m research.project_check evidence/agent/planner-recheck.jsonl
python3 -m research.application evidence/agent/release-check-a.jsonl evidence/agent/release-check-b.jsonl evidence/agent/release-check-c.jsonl
python3 -m unittest tests.test_project_check
```
