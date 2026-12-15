# The first tool call on an Apple M4

With the local Qwen3 0.6B Q4_K_M file, the first answer in each of nine fresh default processes omitted the second lookup on the same question. All nine immediate repeats got both calls right. Changing how the CPU loads weights changed the outcome. It also changed a [greedy prediction in a separate control](native-arm.md). The application keeps its original setting.

## What was exercised

The 10-core M4 had 32 GiB of unified memory. A [native test client](../research/portable_routes.cpp) linked the same [14 archives](../evidence/mac/native/route-link.json) used to build the portable server from [llama.cpp aa16847](https://github.com/ggml-org/llama.cpp/tree/aa16847d7c49c1094d076dc8e1cdd2413b485a98) and the [product patch](../runtime/llama.patch). A second link reproduced its binary hash. The worker loaded the licensed local GGUF ending in `2e1fa`, with zero GPU layers. The catalog 0.6B file uses different quantization. These checks do not estimate its behavior.

A local socket bind was unavailable. The client invoked the real Chat Completions, Responses and Anthropic Messages streaming handlers in process and carried their chunks through pipes to [the decoder](../reflow/protocols.py). The test includes the model, scheduler and server event stream. It excludes HTTP, authentication, gateway admission, desktop and Codex. Each request used greedy decoding. Two slots of 4,096 tokens, prefill 512, one decoding thread and four prompt threads were configured. Only one stream was offered at a time.

## The mixed checks

Each run made 54 requests in three rounds. It checked exact text, a JSON integer, two ordered lookups and an interruption on each API. The interruption closes a counting stream after the first visible text, between two identical requests for the digit 6. Both answers must match, and the first must be correct. This checks decoded output after stream cleanup. It cannot establish which KV pages were used or when memory became reusable.

| Run | Passed / 36 | Interrupted pairs matched / 9 | Ready s | Child peak MiB | Host wake p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Initial default](../evidence/mac/native/routes.jsonl) | 35 | 9 | 9.14 | 1,686.20 | 7.10 |
| [Default again](../evidence/mac/native/suite-default.jsonl) | 35 | 9 | 4.14 | 1,689.22 | 5.56 |
| [Without repacking](../evidence/mac/native/suite-plain.jsonl) | 36 | 9 | 5.95 | 1,486.75 | 6.04 |

The two default runs failed their first Messages tools check with status 200. Those rows preserve the exception class only. The separate diagnostics below retained the actual call counts and arguments. The first recorder also failed to remove an empty temporary directory after writing all observations. The [revised recorder](../research/portable_routes.py) uses a temporary file. The 2,166,807,264-byte RAM estimate included a 1 GiB reserve. The child peaks exclude the rest of the host. An idle process or a single active request cannot validate a two-client capacity prediction.

## Isolate a repeat

With a fixed request for `lookup(4)` then `lookup(7)`, the [first diagnostic](../evidence/mac/native/ordered-default.jsonl) got eight of nine replies right. The first Chat Completions response contained only 4. The [alternative](../evidence/mac/native/ordered-plain.jsonl) got nine of nine. In the [next diagnostic](../evidence/mac/native/route-order.jsonl) 18 fresh workers each received the request twice. In every API the default got zero of three first answers and three of three repeats. All nine misses contained only the first call. With `--no-repack` both attempts passed in all nine processes. The first summary failed on a dataclass import after the rows were saved. The [corrected reader](../research/route_order.py) graded the original file. The default ran first in all three Messages process pairs. This test repeats the same question and cannot show how often new questions fail.

The earlier [numeric worker timings](../evidence/mac/native/route-timing.json) report 169 prompt tokens evaluated on every first call and one on each repeat. Each 20-token answer omitted a call. All 38-token answers passed. These timings were extracted after the run. A digest pairs each timing with its process and replies in the retained file. The worker output itself is private and the grouping relies on the original order. Token counts alone cannot tell us what an answer said.

## Vary prompt reuse

The server's [RAM cache option](../reflow/engine.py) is set to zero. The [slot-level prompt setting](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/common/common.h#L658-L662) is independent. When enabled, a slot can [reuse a matching prefix](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/tools/server/server-context.cpp#L4104-L4118) and [recompute the last token](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/tools/server/server-context.cpp#L4285-L4301).

The [diagnostic](../research/route_cache.py) crosses default and `--no-repack` with explicit `--cache-prompt` and `--no-cache-prompt`. Hold the exact request fixed at 4 then 7. Use a fresh process for each setting and API in each of three rounds. Each worker answers twice. Record both replies and the matched native prompt and generation timings. Require all 36 processes and retain all 72 attempts. A matched reduction requires both first answers and the repeat with reuse disabled to have the same number of prompt tokens evaluated, with fewer evaluated on the repeat with reuse enabled.

Count gains and losses of correct replies and timely credits separately. Each attempt has 90 seconds including launch on the first request. Cap cumulative child peak RSS at 2 GiB and p99 host timer overshoot at 50 ms for each process. Require both calls and distinct identifiers, and report incomplete responses. This is one previously used question. Even a consistent difference cannot authorize a default setting, a speed claim or a general estimate of tool accuracy.

## Test 36 new questions

**Keep the existing buffer setting.** The [predeclared test](https://github.com/nazeeh111/Reflow/blob/dcecce4c401d064e8da531e85e1789e416ed018d/research/PORTABLE.md) ran on the same M4, independently of the one-question cache diagnostic. Every new function and argument tuple was outside the 817 prior exclusions. Each of 72 fresh workers received its question twice. The [original records](../evidence/mac/native/pairs.jsonl) include all 144 offers. The [reconstructed scores](../evidence/mac/native/pairs-summary.json) retain the paired rounds, both interval rules, wrong answers and the late response.

Each cell with counts gives correct / on time out of 18 attempts. Each worker used its normal prompt caching. First latency includes launch. The repeat began after the first answer. No application queue was present. The p95 of 18 observations is the largest.

| Panel and setting | First | Repeat | First p95 s | Repeat p95 s | One call omitted / 36 |
| --- | ---: | ---: | ---: | ---: | ---: |
| A default | 16 / 16 | 14 / 14 | 56.80 | 23.72 | 6 |
| A without repacking | 18 / 18 | 18 / 18 | 46.46 | 13.93 | 0 |
| B default | 17 / 16 | 17 / 17 | 101.53 | 18.56 | 2 |
| B without repacking | 17 / 17 | 18 / 18 | 50.79 | 18.87 | 1 |

The default earned 63 timely answers and 64 correct answers out of 72. The alternative earned 71 of both. On panel B, for a Responses request to look up 19 and 77, the default got the first reply right and missed 77 on the repeat. The alternative missed 77 on its first reply and recovered on the repeat. This is a lost first answer despite a higher total. All nine wrong replies returned only the first requested lookup. All 72 `find_item` replies had both calls. One default Chat Completions request to find 1 and 4 took 101.53 seconds, exceeding 90. There were no incomplete streams.

For additional timely first answers per round of three, the 95% and exact 97.5% paired intervals were [0, 0.67] and [0, 0.83] on A and [−0.33, 0.67] and [−0.50, 0.83] on B. The comparison failed the quality, latency and uncertainty rules. The child high-water mark reached 1,697.84 MiB. The worst p99 overshoot of a 50 ms host timer was 25.44 ms. All 72 processes passed the two resource checks. Timed process lifetimes summed to 2,722.10 s. Host activity and the file cache were uncontrolled. These are short tool requests and say nothing about GPU speed.

```sh
python3 -m research.route_order evidence/mac/native/route-order.jsonl
python3 -m research.portable_pairs evidence/mac/native/pairs.jsonl --mixed evidence/mac/native/suite-plain.jsonl
python3 -m unittest tests.test_portable_routes tests.test_portable_pairs
```


The recorded driver is [the original version](https://github.com/nazeeh111/Reflow/blob/dcecce4c401d064e8da531e85e1789e416ed018d/research/portable_pairs.py). All 144 attempts are present. The current reader requires an additional matching mixed guard before it will flag any positive result for review. Future recording failures preserve any completed reply, elapsed time, failure phase and the count left unattempted. No failed process can qualify.

## Does reuse explain the second answer?

The [repetition test](https://github.com/nazeeh111/Reflow/tree/dea2c446fa86eb820b79f9f71ce585a1205743d7) returned to the known request for lookups 4 then 7. The worker evaluated 169 prompt tokens for every first request. On every immediate repeat it evaluated one token with reuse enabled and 169 with reuse disabled. These counts come from the native slot timing lines. Shorter elapsed time alone would not identify reuse.

Each row covers nine fresh launches, three per API. Every process received the same request twice. First and repeat columns count correct answers even when late. Timely counts only correct answers within 90 seconds with complete resource measurements. Launch is included on the first call. Prompt reuse and CPU packing were selected before each launch.

| Weight packing | Reuse | First correct / 9 | Repeat correct / 9 | Timely / 18 | Late / 18 | Repeat p95 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Default | Off | 0 | 0 | 0 | 10 | 230.51 |
| Default | On | 0 | 9 | 5 | 10 | 221.31 |
| Disabled | Off | 9 | 9 | 8 | 10 | 308.26 |
| Disabled | On | 9 | 9 | 5 | 11 | 669.66 |

Every stream finished. All 27 wrong answers omitted the second lookup. On default settings all nine repeated requests recovered that lookup with reuse enabled. With weight repacking disabled, repeat correctness was unchanged and reuse gained one timely repeat while losing another. There was one distinct question. The result does not show that cached state is always correct, and cannot predict performance on new questions.

On this busy M4, readiness ranged from 9.94 to 170.23 seconds. Peak child RSS was 1,690.17 MiB. The largest process p99 host wake delay was 34.88 ms. Ten launches failed the check that summed timer intervals covered the measured run. Their 20 replies remain in the totals and earn zero credit. Of 72 replies, 45 were correct, 41 were late and 18 earned credit. Host load and the one-question design rule out a serving speed claim. The [lost first answer on a new question](#isolate-a-repeat) remains a reason to keep the original default.

[All 36 launches](../evidence/mac/native/route-cache.jsonl) · [Recomputed totals](../evidence/mac/native/route-cache-summary.json) · [Probe identity](../evidence/mac/native/route-link.json)

```sh
python3 -m research.route_cache evidence/mac/native/route-cache.jsonl
python3 -m unittest tests.test_route_cache
```
