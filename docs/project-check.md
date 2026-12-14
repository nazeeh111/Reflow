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
