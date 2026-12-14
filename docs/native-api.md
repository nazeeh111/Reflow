# The first tool call on an Apple M4

With the local Qwen3 0.6B Q4_K_M file, every first answer to one repeated question omitted the second lookup on the default CPU path. All nine immediate repeats got both calls right. Changing how the CPU loads weights changed the outcome. It also changed a [greedy prediction in a separate control](native-arm.md). The application keeps its original setting.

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

With a fixed request for `lookup(4)` then `lookup(7)`, the [first diagnostic](../evidence/mac/native/ordered-default.jsonl) got eight of nine replies right. The first Chat Completions response contained only 4. The [alternative](../evidence/mac/native/ordered-plain.jsonl) got nine of nine. In the [next diagnostic](../evidence/mac/native/route-order.jsonl) 18 fresh workers each received the request twice. In every API the default got zero of three first answers and three of three repeats. All nine misses contained only the first call. With `--no-repack` both attempts passed in all nine processes. The first summary failed on a dataclass import after the rows were saved. The [corrected reader](../research/route_order.py) graded the original file. This test repeats the same question and cannot show how often new questions fail.

The earlier [numeric worker timings](../evidence/mac/native/route-timing.json) report 169 prompt tokens evaluated on every first call and one on each repeat. Each 20-token answer omitted a call. All 38-token answers passed. These timings were extracted after the run. A digest pairs each timing with its process and replies in the retained file. The worker output itself is private and the grouping relies on the original order. Token counts alone cannot tell us what an answer said.

## Vary prompt reuse

The server's [RAM cache option](../reflow/engine.py) is set to zero. The [slot-level prompt setting](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/common/common.h#L658-L662) is independent. When enabled, a slot can [reuse a matching prefix](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/tools/server/server-context.cpp#L4104-L4118) and [recompute the last token](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/tools/server/server-context.cpp#L4285-L4301).

The [diagnostic](../research/route_cache.py) crosses default and `--no-repack` with explicit `--cache-prompt` and `--no-cache-prompt`. Hold the exact request fixed at 4 then 7. Use a fresh process for each setting and API in each of three rounds. Each worker answers twice. Record both replies and the matched native prompt and generation timings. Require all 36 processes and retain all 72 attempts. A matched reduction requires both first answers and the repeat with reuse disabled to have the same number of prompt tokens evaluated, with fewer evaluated on the repeat with reuse enabled.

Count gains and losses of correct replies and timely credits separately. Each attempt has 90 seconds including launch on the first request. Cap cumulative child peak RSS at 2 GiB and p99 host timer overshoot at 50 ms for each process. Require both calls and distinct identifiers, and report incomplete responses. This is one previously used question. Even a consistent difference cannot authorize a default setting, a speed claim or a general estimate of tool accuracy.
