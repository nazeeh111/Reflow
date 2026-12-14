# Check the allocator operations on CPU

The [frozen simulation](SCENARIOS.md) models admission, graph capture, KV storage and deadlines. A CPU can test the references and integer accounting that such a policy depends on. It cannot verify page addresses, GPU driver allocations, numerical predictions, GPU launch times or an engine speed advantage.

## Check the original peak occupancy readings

The original `kv_peak_pages` field samples logical ownership after the scheduler finishes granting a batch. One grant can fill the pool before the next grant removes a whole idle prefix. This can hide a brief peak. The [replay](pool_replay.py) now tracks occupancy at **every grant and release**. Independently sum the private reservations and shared prefixes, check references and reconcile the old readings at every batch boundary. Require the original admission decisions and every original output field to agree before producing the corrected observations.

Of 3,200 cold and warm phases in the [original recording](../evidence/simulation/replays.jsonl), 184 understated the peak by one to eight pages, including 93 cold and 91 warm. None of the 100 maxima across a scenario, policy and phase changed. The [complete correction](../evidence/simulation/occupancy.json) gives the affected seeds, settings and both readings. For example, the warm large-chunk control without capture in the tight scenario reached 448 pages after a grant and recorded 447 at the busiest batch boundary. The trace pair starts at seed `4303667444272458674`.

The entire KV pool stays physically committed during these grants. Evicting a logical prefix gives another request room in that pool and credits zero physical bytes. The observed discrepancy does not change a modeled free-memory balance, capture, admission or deadline result. The original raw ledger and all hashes remain available. Use the correction for individual phase maxima.

## Independent implementation checks

Use the four fixed policies in both the tight and pinned scenarios, all 32 crossover directions and both cache phases. Require all 512 phases to regenerate identically before interpreting a result. These reuse existing traces. The [plan](../evidence/simulation/allocator-plan.json) contains the expected action digests, without claiming that external components ran.

- Feed the [vLLM 0.31.0 block pool](https://github.com/vllm-project/vllm/blob/db9527a46873454610df6dbedf79a36d6bf1a7f6/vllm/v1/core/block_pool.py) the simulated sequence of logical reservations. Allow for its separate null block. The test holds one additional reference for each retained prefix so Reflow's simulated group eviction order remains in control. Touch shared blocks, verify actual identity and read-only status, allocate private tails and release them at the observed boundary. Never publish an abandoned miss. Check available block counts after each operation. A queued request can retry repeatedly. Count these waits separately from arrivals and rejections. At drain require every block available again. A separate four-block control exercises the pool's own eviction order, protects a live reader and tests that a group identifier cannot alias another.
- Use the original [Magnitude graph pool](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/seismic/backends/cuda/src/graph_cost.rs#L280-L330) and its [pooled pricing](https://github.com/magnitudedev/magnitude/blob/7b6ee6945995776aa16ea17b6eebad8363e3d0fc/inference/seismic/compiler/src/graph_cost.rs#L281-L287). Compile five stock tests and a [test-only probe](graph_accounting.rs) with Rust 1.91.1. Take the 96 nonempty graph inventories and all 15 nonempty bucket subsets. Instantiate and drop each set twice in opposite orders. Use 112, 113, 240 and 241 launch nodes to cross 2 and 4 MiB rounding boundaries under the upstream unmeasured price. These are synthetic sizes. Test all 1,124 updates, separating the live price from the retained high-water mark, and check that an unpriceable insertion cannot change the prior state. This CPU test of the CUDA backend creates no CUDA context.

Both controls run separately in a non-root Linux namespace with only loopback. The [launcher](../tools/check_pools.py) verifies the source files and CPU wheel version. The [workflow](../.github/workflows/encoding.yml) selects the `pools` input. An execution result requires independent reconstruction of the exact ledger digest and revision. Neither library is shipped as a new dependency.

```sh
python3 -m unittest tests.test_pool_replay
python3 -m research.pool_replay
python3 -m research.pool_replay --all
```

The first numerical command reconstructs the expected histories. The second covers all 102,400 original simulated arrivals, including the cases outside the two allocator checks.

## Recorded CPU result

The [first job](https://github.com/nazeeh111/Reflow/actions/runs/49404218708/job/152061937471) passed the five upstream tests and compared 111 graph histories and 512 KV histories against the [frozen test code](https://github.com/nazeeh111/Reflow/tree/e2095bb07a20a9a8598331f9cf4dbe8cbb2305da). The [result](../evidence/simulation/allocator-check.json) was reconstructed from the numerical plan, source hashes and binary digest. Its complete JSON SHA-256 matches the [original job notice](../evidence/simulation/allocator-receipt.json). The archive digest identifies the separate ZIP. The compressed archive was not retrieved locally.

The block histories contain 16,384 synthetic arrivals. There were 15,690 grants and the same number of releases. Another 662 arrivals were rejected or exceeded capacity and 32 cancellations occurred before a grant. Of the granted requests, 480 canceled while live. The replay checked 7,619 prefix hits including 4,343 acquired while another simulated request held the prefix. It also checked 51,792 logical page evictions and 115,217 failed reservation attempts, including repeated waits. Those attempts are not additional arrivals.

The tested vLLM block pool held an additional reference for each prefix owned by the replay. The real vLLM scheduler did not select those requests. Magnitude's actual pool accounting preserved its prior charge on drop and refused an unpriceable insertion without changing the live count. The graph node counts and page requests were synthetic, with no comparison of device throughput or observed free bytes.

The first control allocated all three available blocks at once. The partial eviction check could pass even if the idle prefix was chosen before an uncached page. A [revised check](../tools/check_pools.py) first requests two blocks, requires both to be uncached and verifies that both lookups still work. The third request must acquire the idle prefix's page and preserve the live reader. A synthetic priority reversal fails the intermediate check. The first receipt does not attest that additional step.

The [second job](https://github.com/nazeeh111/Reflow/actions/runs/49406595320/job/152070313824) passed that order check on vLLM's CPU block pool and repeated the same 512 page histories and 111 graph histories. The [reconstructed result](../evidence/simulation/priority-check.json) includes the checker hash. The full file digest matches the job notice in the [second receipt](../evidence/simulation/priority-receipt.json). Both runs used the same upstream sources and replay plan. The second receipt covers the stricter ordering check. Neither run directly measured physical release.
