"""Opt-in matched serving experiment. No model download or cloud runner.
Run the servers only on an isolated, single-user Linux NVIDIA host.
"""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import contextlib
import hashlib
import http.client
import importlib.metadata
import json
import os
import platform
import random
import secrets
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path

from reflow.client import sse
from reflow.models import CATALOG, inspect_gguf
from .measure import distribution, identity, file_hash, Pulse, paired_interval
from .protocols import decode, payload

CLOCK = time.perf_counter
GIB = 1 << 30
VLLM = "0.20.1"
ENGINE_SHA = "7b6ee6945995776aa16ea17b6eebad8363e3d0fc"
ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Arm:
    engine: str
    prefill: int
    slots: int
    capture: bool | None
    prefix: bool | None
    kv_bytes: int | None

    @property
    def name(self):
        return self.engine + "-" + identity(asdict(self))[:10]


def grid(concurrency, kv):
    if concurrency not in (2, 4, 8) or kv < 256 << 20:
        raise ValueError("choose 2, 4 or 8 live requests and at least 256 MiB KV")
    # Same offered workload and memory ceiling. The stock arm has upstream
    # state planning for a single conversation, not a concurrency guarantee.
    arms = [Arm("stock", x, 1, None, None, None) for x in (0, 128, 512)]
    arms += [Arm("reflow", x, n, None, None, None)
             for n in (1, concurrency) for x in (0, 128, 512)]
    arms += [Arm("vllm", x, n, graphs, cache, budget)
             for n in (1, concurrency) for x in (128, 512) for graphs in (False, True)
             for cache in (False, True) for budget in (kv // 2, kv)]
    return arms


def command(arm, args, port):
    common = ["--host", "127.0.0.1", "--port", str(port)]
    if arm.engine == "vllm":
        cmd = [sys.executable, "-m", "vllm.entrypoints.openai.api_server",
               "--model", str(args.weights), "--tokenizer", str(args.tokenizer),
               "--served-model-name", "fixed", "--max-model-len", str(args.context),
               "--dtype", "half", "--kv-cache-dtype", "auto", "--seed", "11",
               "--generation-config", "vllm", "--max-num-seqs", str(arm.slots),
               "--max-num-batched-tokens", str(arm.prefill), "--enable-chunked-prefill",
               "--kv-cache-memory-bytes", str(arm.kv_bytes),
               "--enable-prefix-caching" if arm.prefix else "--no-enable-prefix-caching"]
        if arm.capture:
            sizes = sorted({1, arm.slots, max(1, arm.slots // 2)})
            cmd += ["--compilation-config", json.dumps({"cudagraph_mode": "FULL_DECODE_ONLY",
                                                       "cudagraph_capture_sizes": sizes})]
        else:
            cmd += ["--enforce-eager"]
    else:
        cmd = [str(getattr(args, arm.engine)), "--model", str(args.weights), "--no-projector",
               "--device", "cuda", "--served-model", "fixed", "--context-tokens", str(args.context),
               "--method", "plain", "--kv-codec", "dense", "--tuning-budget", str(args.tuning_seconds),
               "--cache-dir", str(args.trial_dir / "kernels")]
        if arm.prefill:
            cmd += ["--prefill-tokens", str(arm.prefill)]
        if arm.engine == "stock":
            # Upstream opens a local OTLP exporter. No collector or external
            # network is used in this isolated benchmark namespace.
            cmd += ["--telemetry", "http://127.0.0.1:9/v1/traces"]
    return cmd + common


def trace(seed, concurrency):
    """Same exact bytes, costs, and output checks for all arms."""
    rng = random.Random(seed)
    common = "You are reading a local build report. " + "Build output checked. " * 64
    jobs = []
    for i in range(max(8, concurrency * 2)):
        n = rng.randrange(10, 90)
        mode = ("text", "schema", "tools", "text")[i % 4]
        if mode == "tools":
            prompt = f"Call lookup once for n={n}. Do not call anything else."
        elif mode == "schema":
            prompt = f"Return a JSON object containing only n set to {n}."
        else:
            prompt = f"Reply with only the decimal result of {n - 3} + 3."
        if i % 4 in (0, 1):
            prompt = common + prompt
        body = payload("chat", "fixed", prompt, mode, limit=96)
        body.update(seed=11, top_p=1.0, stream_options={"include_usage": True})
        jobs.append(dict(id=i, body=body, expected=n, mode=mode, at_ms=(i // concurrency) * 300,
                         budget_ms=8000 if mode == "tools" else 5000))
    return jobs


def grade(result, job):
    if job["mode"] == "text":
        return not result["calls"] and result["text"].strip() == str(job["expected"])
    if job["mode"] == "tools":
        if len(result["calls"]) != 1 or result["calls"][0]["name"] != "lookup":
            return False
        obj = result["calls"][0]["arguments"]
    else:
        if result["calls"]:
            return False
        obj = json.loads(result["text"])
    return obj == {"n": job["expected"]} and type(obj["n"]) is int


def request(port, key, job, origin, ready):
    arrived = origin + job["at_ms"] / 1000
    time.sleep(max(0, arrived-CLOCK()))
    row = {"id": job["id"], "correct": False, "output_tokens": None, "first_ms": None,
           "server_queue_ms": None, "budget_ms": job["budget_ms"], "status": "error"}
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    events, stamps, queued_at, queued_ms = [], [], None, 0.0
    row["dispatch_wait_ms"] = max(0, (CLOCK()-arrived)*1000)
    try:
        client.request("POST", "/v1/chat/completions", json.dumps(job["body"]).encode(),
                       {"Content-Type": "application/json", "Authorization": "Bearer "+key,
                        "Magnitude-Include-Progress": "true"})
        response = client.getresponse()
        if response.status != 200:
            row["status"] = "rejected" if response.status in (400, 413, 422, 429, 503) else "http_error"
            row["http"] = response.status
        else:
            if response.getheader("X-Reflow-Queue-Ms"):
                row["server_queue_ms"] = float(response.getheader("X-Reflow-Queue-Ms"))
            for event in sse(response):
                events.append(event)
                if event == "[DONE]":
                    break
                if event.get("timings"):
                    row["timings"] = timing = event["timings"]
                    if "time_to_first_token_ms" in timing and "prompt_ms" in timing:
                        # This residual also includes preprocessing. A queued-to-prefill
                        # event interval can include an entire prefill dispatch.
                        row["ttft_less_prompt_ms"] = timing["time_to_first_token_ms"] - timing["prompt_ms"]
                if phase := event.get("progress"):
                    now = CLOCK()
                    row.setdefault("progress", []).append([round((now-arrived)*1000, 3), phase["phase"]])
                    if phase["phase"] == "queued" and queued_at is None:
                        queued_at = now
                    elif phase["phase"] != "queued" and queued_at is not None:
                        queued_ms += 1000*(now-queued_at)
                        queued_at = None
                    row["native_queue_ms"] = queued_ms
                if event.get("usage"):
                    row["output_tokens"] = event["usage"]["completion_tokens"]
                    row["input_tokens"] = event["usage"]["prompt_tokens"]
                    row["cached_tokens"] = (event["usage"].get("prompt_tokens_details") or {}).get("cached_tokens")
                for choice in event.get("choices", []):
                    delta = choice.get("delta") or {}
                    if delta.get("content") or delta.get("tool_calls"):
                        stamps.append(CLOCK())
                if CLOCK() - arrived > 60:
                    raise TimeoutError()
            finished = CLOCK()
            result = decode(events, "chat")
            row["status"] = "complete"
            row["tool_ids"] = [x["id"] for x in result["calls"]]
            row["answer"] = [result["text"], [[x["name"], x["arguments"]] for x in result["calls"]]]
            row["correct"] = grade(result, job)
            row["output_hash"] = identity([result["text"], [(x["name"], x["arguments"]) for x in result["calls"]]])
    except Exception as e:
        row.update(status=type(e).__name__, correct=False)
    finally:
        client.close()
    row["e2e_ms"] = ((finished if row["status"] == "complete" else CLOCK()) - arrived)*1000
    if stamps:
        row["first_ms"] = (stamps[0] - arrived)*1000
    row["stream_gaps_ms"] = [(b-a)*1000 for a, b in zip(stamps, stamps[1:])]
    return row


def device():
    tool = shutil.which("nvidia-smi")
    if not tool:
        raise RuntimeError("no nvidia-smi available, no GPU measurements")
    response = subprocess.check_output([tool, "--query-gpu=name,driver_version,memory.total,memory.used",
                                        "--format=csv,noheader,nounits"], timeout=8, text=True).strip().splitlines()
    if len(response) != 1:
        raise RuntimeError("exactly one visible consumer GPU required")
    name, driver, capacity, used = response[0].split(", ")
    if "GeForce" not in name:
        raise RuntimeError("this protocol requires a consumer GeForce")
    return dict(name=name, driver=driver, capacity=int(capacity)<<20, used=int(used)<<20)


def group_rss(group):
    """Conservative Linux process-group RSS, shared pages may be counted twice."""
    pages = 0
    seen = False
    for path in Path("/proc").glob("[0-9]*/statm"):
        pid = int(path.parent.name)
        try:
            belongs = os.getpgid(pid) == group
        except ProcessLookupError:
            continue
        if not belongs:
            continue
        pages += int(path.read_text().split()[1])
        if group == pid:
            seen = True
    if not seen or not pages:
        raise RuntimeError("missing worker RSS")
    return pages * os.sysconf("SC_PAGE_SIZE")


class Sample:
    def __init__(self, group):
        self.group = group
        self.readings = []
        self.error = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.sample, daemon=True)

    def sample(self):
        try:
            while True:
                self.readings.append((CLOCK(), group_rss(self.group), device()["used"]))
                if self.stop.wait(.2):
                    break
        except Exception as exc:
            self.error = type(exc).__name__

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(timeout=12)


def run_phase(args, process, jobs, phase, start, port, key):
    with Pulse() as pulse, Sample(process.pid) as sample:
        if phase == "cold":
            wait_ready(process, port, key, args.startup_timeout)
        ready = CLOCK()
        with futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            results = [pool.submit(request, port, key, job, start, ready) for job in jobs]
            rows = [r.result() for r in results]
        wall = CLOCK()-start
    rss = max((r[1] for r in sample.readings), default=0)
    vram = max((r[2] for r in sample.readings), default=0)
    delay = distribution(pulse.delay)
    eligible = bool(not sample.error and sample.readings and 0 < rss <= args.ram_mib << 20
                    and 0 < vram <= args.vram_mib << 20
                    and delay["p99"] is not None and delay["p99"] <= args.host_ms)
    timely = sum(r["correct"] and r["e2e_ms"] <= r["budget_ms"] for r in rows)
    output = [r["output_tokens"] for r in rows]
    gaps = [b[0]-a[0] for a, b in zip(sample.readings, sample.readings[1:])]
    return dict(phase=phase, elapsed_seconds=wall, load_seconds=ready-start, rows=rows, eligible=eligible,
                correct=sum(r["correct"] for r in rows), on_time=timely, credited=timely if eligible else 0,
                rejected=sum(r["status"] == "rejected" for r in rows), failures=sum(not r["correct"] for r in rows),
                sample_count=len(sample.readings), max_sample_gap_s=max(gaps, default=None),
                monitor_failure=sample.error, process_group_rss_peak=rss or None, device_used_peak=vram or None,
                wake_ms=delay, first_ms=distribution(r["first_ms"] for r in rows),
                e2e_ms=distribution(r["e2e_ms"] for r in rows),
                stream_gap_ms=distribution(x for r in rows for x in r["stream_gaps_ms"]),
                dispatch_wait_ms=distribution(r["dispatch_wait_ms"] for r in rows),
                server_queue_ms=distribution(r["server_queue_ms"] for r in rows),
                output_tokens_s=sum(output)/wall if all(type(x) is int for x in output) else None,
                completed_s=sum(r["status"] == "complete" for r in rows)/wall)


def wait_ready(process, port, key, timeout):
    due = CLOCK()+timeout
    while process.poll() is None and CLOCK() < due:
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as client:
            try:
                client.request("GET", "/v1/models", headers={"Authorization": "Bearer "+key})
                response = client.getresponse()
                if response.status == 200 and any(x["id"] == "fixed" for x in json.loads(response.read())["data"]):
                    return
            except (OSError, http.client.HTTPException, ValueError, KeyError):
                pass
        time.sleep(.25)
    raise RuntimeError("startup or readiness failure")


def run_pair(args, arm, jobs, index, stage):
    """Direct serving endpoints only. Keep policy tuning outside held-out runs."""
    key = secrets.token_hex(32)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LD_LIBRARY_PATH", "LANG")}
    env.update(CUDA_VISIBLE_DEVICES="0", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", DO_NOT_TRACK="1",
               VLLM_NO_USAGE_STATS="1", VLLM_API_KEY=key, REFLOW_WORKER_KEY=key,
               REFLOW_CONVERSATIONS=str(arm.slots), VLLM_HOST_IP="127.0.0.1")
    phases, process, issue = [], None, None
    args.trial_dir = Path(tempfile.mkdtemp(dir=args.work, prefix=f"{stage}-{index}-{arm.name}-"))
    env.update(XDG_CACHE_HOME=str(args.trial_dir / "xdg"), CUDA_CACHE_PATH=str(args.trial_dir / "cuda"),
               TORCHINDUCTOR_CACHE_DIR=str(args.trial_dir / "inductor"),
               VLLM_CACHE_ROOT=str(args.trial_dir / "vllm"))
    begin = CLOCK()
    try:
        with (args.trial_dir / "worker.log").open("xb") as log:
            process = subprocess.Popen(command(arm, args, port), stdout=log, stderr=log,
                                       stdin=subprocess.DEVNULL, env=env, start_new_session=True)
            for phase in ("cold", "warm"):
                start = begin if phase == "cold" else CLOCK()
                phases.append(run_phase(args, process, jobs, phase, start, port, key))
    except Exception as exc:
        issue = type(exc).__name__
        for phase in ("cold", "warm")[len(phases):]:
            phases.append(dict(phase=phase, eligible=False, credited=0, correct=0, on_time=0, failures=len(jobs),
                               rows=[dict(id=j["id"], status="unavailable", correct=False, budget_ms=j["budget_ms"],
                                          e2e_ms=max(0, (CLOCK()-begin)*1000-j["at_ms"])) for j in jobs]))
    finally:
        if process:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=25)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=10)
    return {"arm": arm.name, "stage": stage, "index": index, "workload": identity(jobs), "phases": phases,
            "elapsed_seconds": CLOCK()-begin, "error": issue}


def tokenizer_identity(path):
    if not path.is_dir() or not (path / "tokenizer.json").is_file():
        raise ValueError("provide a local data-only tokenizer directory")
    files = {}
    for item in sorted(path.iterdir()):
        if (not item.is_file() or item.is_symlink() or item.suffix not in (".json", ".txt", ".model", ".jinja")
                or item.name.startswith(".")):
            raise ValueError("unexpected tokenizer asset")
        if item.suffix == ".json" and item.name != "tokenizer.json":
            if "auto_map" in json.loads(item.read_bytes()):
                raise ValueError("model-supplied executable code refused")
        files[item.name] = file_hash(item)
    return identity(files)


def select(tuned, candidates):
    scored = []
    for arm in candidates:
        pairs = [x for x in tuned if x["arm"] == arm.name]
        phases = [p for x in pairs for p in x["phases"]]
        if not phases or any(x["error"] for x in pairs) or not all(p["eligible"] for p in phases):
            continue
        scored.append(((sum(p["credited"] for p in phases), sum(p["correct"] for p in phases),
                        -sum(x["elapsed_seconds"] for x in pairs)), arm))
    return max(scored, key=lambda pair: pair[0])[1] if scored else None


def run(args):
    arms = grid(args.concurrency, args.kv_mib<<20)
    gpu = device()
    from tools.offline_codex import isolation
    if not isolation():
        raise RuntimeError("run inside a disconnected Linux network namespace with only loopback")
    if importlib.metadata.version("vllm") != VLLM:
        raise RuntimeError("expected vLLM version "+VLLM)
    if args.vram_mib << 20 > gpu["capacity"]:
        raise ValueError("requested device budget exceeds hardware")
    if file_hash(args.weights) != CATALOG["qwen35-08b"]["sha256"]:
        raise ValueError("weight pin mismatch")
    inspect_gguf(args.weights)
    args.work.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.work.stat().st_mode & 0o077:
        raise ValueError("use private worker log directory")
    known = json.loads((ROOT / "runtime/lock.json").read_text())
    if known["magnitude"]["commit"] != ENGINE_SHA:
        raise ValueError("runtime lock changed")
    meta = dict(weights=file_hash(args.weights), tokenizer=tokenizer_identity(args.tokenizer),
                stock=file_hash(args.stock), reflow=file_hash(args.reflow), gpu=gpu, vllm=VLLM,
                magnitude_pin=ENGINE_SHA, context=args.context, concurrency=args.concurrency,
                grid=[asdict(a) | {"name": a.name} for a in arms], host_limit_ms=args.host_ms,
                vram_limit_mib=args.vram_mib, ram_limit_mib=args.ram_mib, rounds=args.rounds,
                tuning_repeats=args.tune_rounds, kernel_budget_s=args.tuning_seconds,
                harness=file_hash(Path(__file__)), os=platform.release(), cpu_count=os.cpu_count())
    with args.output.open("x") as f:
        def emit(obj):
            print(json.dumps(obj, allow_nan=False, separators=(",", ":")), file=f, flush=True)
        emit({"configuration": meta, "id": identity(meta)})
        tuning = []
        for i in range(args.tune_rounds):
            jobs = trace(100+i, args.concurrency)
            emit({"tune_seed": 100+i, "jobs": jobs})
            for arm in arms[::(-1 if i % 2 else 1)]:
                pair = run_pair(args, arm, jobs, i, "tune")
                tuning.append(pair)
                emit(pair)
        groups = {
            "stock": [a for a in arms if a.engine == "stock"],
            "reflow": [a for a in arms if a.engine == "reflow"],
            "vllm-eager": [a for a in arms if a.engine == "vllm" and not a.capture],
            "vllm-graphs": [a for a in arms if a.engine == "vllm" and a.capture],
            "vllm-simple": [a for a in arms if a.engine == "vllm" and not a.capture and not a.prefix],
            "vllm-joint": [a for a in arms if a.engine == "vllm" and a.capture and a.prefix],
        }
        winners = {k: select(tuning, group) for k, group in groups.items()}
        emit({"frozen": {k: a.name if a else None for k, a in winners.items()},
              "tuning_seconds": sum(x["elapsed_seconds"] for x in tuning)})
        os.fsync(f.fileno())
        if not winners["stock"] or not winners["reflow"] or not any(
                a and a.engine == "vllm" for a in winners.values()):
            raise RuntimeError("no matched eligible comparator, retaining failed trials")
        ordered = list(dict.fromkeys([arms[0], *filter(None, winners.values())]))
        rng = secrets.SystemRandom()
        for i in range(args.rounds):
            seed = rng.randrange(1 << 32, 1 << 63)
            jobs = trace(seed, args.concurrency)
            emit({"held_out_seed": seed, "jobs": jobs})
            for arm in ordered[::(-1 if i % 2 else 1)]:
                emit(run_pair(args, arm, jobs, i, "test"))
        stable = (file_hash(args.weights) == meta["weights"] and tokenizer_identity(args.tokenizer) == meta["tokenizer"]
                  and file_hash(args.stock) == meta["stock"] and file_hash(args.reflow) == meta["reflow"])
        emit({"finished": True, "artifacts_unchanged": stable, "promotion": False,
              "review_needed": ["exact rendered prompt token IDs", "effective cache dtype",
                                "actual capture and allocator costs", "server queue breakdown",
                                "per-task output parity", "uncertainty and tuning payback"]})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for field in ("stock", "reflow", "weights", "tokenizer", "work", "output"):
        ap.add_argument("--"+field, type=lambda s: Path(s).resolve(), required=True)
    ap.add_argument("--ram-mib", type=int, required=True)
    ap.add_argument("--vram-mib", type=int, required=True)
    ap.add_argument("--kv-mib", type=int, default=1024)
    ap.add_argument("--tuning-seconds", type=int, default=15)
    ap.add_argument("--host-ms", type=float, default=50)
    ap.add_argument("--context", type=int, default=4096)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--tune-rounds", type=int, default=2)
    ap.add_argument("--startup-timeout", type=int, default=1200)
    args = ap.parse_args()
    if args.context < 1024 or args.rounds < 5 or args.tune_rounds < 2:
        ap.error("minimum 1024 context, 5 paired rounds, 2 tuning rounds")
    run(args)


if __name__ == "__main__":
    main()
