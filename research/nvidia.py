"""Opt-in matched serving experiment. No model download or cloud runner.
Run the servers only on an isolated, single-user Linux NVIDIA host.
"""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import contextlib
from functools import lru_cache
import http.client
import io
import json
import math
import os
import platform
import random
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, asdict
from pathlib import Path

from reflow.client import sse
from . import gpu_inputs
from .gpu_inputs import VLLM
from .measure import distribution, identity, file_hash
from reflow.client import strict_json
from .protocols import decode, payload

CLOCK = time.perf_counter
GIB = 1 << 30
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
             for n in (1, concurrency) for x in (128, 512) for graphs in (False, None, True)
             for cache in (False, True) for budget in (kv // 2, kv)]
    return arms


def command(arm, args, port):
    common = ["--host", "127.0.0.1", "--port", str(port)]
    if arm.engine == "vllm":
        cmd = [sys.executable, "-m", "vllm.entrypoints.launchers.api_server.entry",
               "--model", str(args.weights), "--tokenizer", str(args.tokenizer),
               "--hf-config-path", str(args.tokenizer), "--enable-prompt-tokens-details",
               "--chat-template", str(args.trial_dir / "matched.jinja"),
               "--model-loader-extra-config", json.dumps({"mm_proj": str(args.projector)}),
               "--served-model-name", "fixed", "--max-model-len", str(args.context),
               "--dtype", "half", "--kv-cache-dtype", "auto", "--seed", "11",
               "--language-model-only", "--enable-auto-tool-choice", "--tool-call-parser", "qwen3_coder",
               "--generation-config", "vllm", "--max-num-seqs", str(arm.slots),
               "--max-num-batched-tokens", str(arm.prefill), "--enable-chunked-prefill",
               "--kv-cache-memory-bytes", str(arm.kv_bytes),
               "--enable-prefix-caching" if arm.prefix else "--no-enable-prefix-caching"]
        if arm.capture:
            sizes = sorted({1, arm.slots, max(1, arm.slots // 2)})
            cmd += ["--compilation-config", json.dumps({"cudagraph_mode": "FULL_DECODE_ONLY",
                                                       "cudagraph_capture_sizes": sizes})]
        elif arm.capture is None:
            cmd += ["--compilation-config", json.dumps({"cudagraph_mode": "NONE"})]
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


def trace(seed, concurrency, *, values=None):
    """Same exact bytes, costs, and output checks for all arms."""
    rng = random.Random(seed)
    common = "You are reading a local build report. " + "Build output checked. " * 64
    jobs = []
    for i in range(max(8, concurrency * 2)):
        n = rng.randrange(10, 90) if values is None else values[i]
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
        obj = strict_json(result["text"])
    return obj == {"n": job["expected"]} and type(obj["n"]) is int


class _DeadlineReader(io.RawIOBase):
    """Give HTTPResponse an absolute deadline even within a partial SSE line."""

    def __init__(self, connection, deadline):
        self.connection = connection
        self.deadline = deadline
        self.idle_timeout = connection.gettimeout()
        # A real socket file retains the descriptor when the HTTP peer says
        # Connection: close. There must be only one buffer above the raw reads.
        self.raw = connection.makefile("rb", buffering=0)

    def makefile(self, mode):
        if mode != "rb":
            raise ValueError("expected a binary response reader")
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, buffer):
        remaining = self.deadline - CLOCK()
        if remaining <= 0:
            raise TimeoutError()
        self.connection.settimeout(remaining if self.idle_timeout is None else min(self.idle_timeout, remaining))
        return self.raw.readinto(buffer)

    def close(self):
        if not self.closed:
            self.raw.close()
        super().close()


def request(port, key, job, origin, ready):
    arrived = origin + job["at_ms"] / 1000
    time.sleep(max(0, arrived-CLOCK()))
    row = {"id": job["id"], "correct": False, "output_tokens": None, "first_ms": None,
           "server_queue_ms": None, "budget_ms": job["budget_ms"], "status": "error"}
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=job.get("socket_timeout_s",30))
    events, stamps, queued_at, queued_ms = [], [], None, 0.0
    row["dispatch_wait_ms"] = max(0, (CLOCK()-arrived)*1000)
    deadline = max(arrived,ready)+job["observation_s"] if "observation_s" in job else None
    try:
        if deadline is not None:
            client.timeout=min(client.timeout,deadline-CLOCK())
            if client.timeout<=0:
                raise TimeoutError()
        headers = {"Content-Type": "application/json", "Authorization": "Bearer "+key,
                   "Magnitude-Include-Progress": "true"}
        if job.get("send_target"):
            row["target_ms"] = max(1, int(job["budget_ms"] - row["dispatch_wait_ms"]))
            headers["X-Reflow-Target-Ms"] = str(row["target_ms"])
        client.request("POST", "/v1/chat/completions", json.dumps(job["body"]).encode(), headers)
        if deadline is not None:
            # Closing a blocked socket from another thread need not wake recv.
            # Bound every underlying read, including status, headers and framing.
            client.response_class = lambda sock, *args, **opts: http.client.HTTPResponse(
                _DeadlineReader(sock, deadline), *args, **opts)
        response = client.getresponse()
        row["http"] = response.status
        if deadline is not None and CLOCK()>=deadline:
            raise TimeoutError()
        if response.getheader("X-Reflow-Queue-Ms"):
            row["server_queue_ms"] = float(response.getheader("X-Reflow-Queue-Ms"))
        if response.status != 200:
            row["status"] = "rejected" if response.status in (400, 413, 422, 429, 503) else "http_error"
        else:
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
                    if phase["phase"] == "prefill":
                        row.setdefault("prefill_counts", []).append(
                            [phase.get(k) for k in ("completed_tokens","total_tokens","cached_tokens")])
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
                # A slow cold launch still counts against the arrival deadline,
                # but it must not cancel a request on its first progress frame.
                if CLOCK() - max(arrived, ready) > job.get("stream_timeout_s",60):
                    raise TimeoutError()
            finished = CLOCK()
            if deadline is not None and finished>=deadline:
                raise TimeoutError()
            result = decode(events, "chat")
            row["status"] = "complete"
            row["tool_ids"] = [x["id"] for x in result["calls"]]
            row["answer"] = [result["text"], [[x["name"], x["arguments"]] for x in result["calls"]]]
            row["correct"] = grade(result, job)
            row["output_hash"] = identity([result["text"], [(x["name"], x["arguments"]) for x in result["calls"]]])
    except Exception as e:
        row.update(status=type(e).__name__, correct=False)
    finally:
        if deadline is not None and row["status"]!="complete" and CLOCK()>=deadline:
            row.update(status="TimeoutError",correct=False)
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

    def take(self):
        if self.error:
            return
        try:
            rss = group_rss(self.group)
            used = device()["used"]
            self.readings.append((CLOCK(), rss, used))
        except Exception as exc:
            self.error = type(exc).__name__

    def sample(self):
        while not self.stop.wait(.2):
            self.take()
            if self.error:
                return

    def __enter__(self):
        self.take()
        self.thread.start()
        return self

    def __exit__(self, *exc):
        if not self.thread.is_alive() and not self.error:
            self.error = "sampler stopped early"
        self.stop.set()
        self.thread.join(timeout=12)
        if self.thread.is_alive():
            self.error = self.error or "sampler stalled"
        self.take()

    def covered(self, begin, end):
        if self.error or len(self.readings) < 2 or self.readings[-1][0] < end:
            return False
        times = [begin, *(row[0] for row in self.readings)]
        return (all(0 <= b-a <= 1.0 for a,b in zip(times, times[1:])) and
                all(r > 0 and v >= 0 for _,r,v in self.readings))


def capture_report(path):
    """vLLM's rounded self-report. It is not a physical release measurement."""
    matches = []
    if path.is_file():
        with path.open("r", errors="replace") as log:
            for line in log:
                result = re.search(r"Graph capturing finished in ([0-9.]+) secs, took (-?[0-9.]+) GiB", line)
                if result:
                    matches.append(dict(rounded_seconds=float(result[1]), reported_gib=float(result[2])))
    return matches or None


def _gpu_bodies(seed,concurrency,values=None):
    work=trace(seed,concurrency,values=values)
    for item in work:
        body=item["body"]
        body.pop("enable_thinking",None)
        body["chat_template_kwargs"]={"enable_thinking":False}
    return work


@lru_cache(maxsize=1)
def _families():
    # Serialize the actual request bodies. A numeric value used by one family
    # may still be unseen in another. Positions four and above repeat the pattern.
    return tuple(tuple(identity(t["body"]) for t in _gpu_bodies(0,4,[n]*8)[:4])
                 for n in range(10,90))


def gpu_trace(seed,concurrency,*,exclude=None):
    if type(seed) is not int or not 0<=seed<2**63:
        raise ValueError("expected a 63-bit draw")
    if exclude is None:
        return _gpu_bodies(seed,concurrency)
    width=max(8,concurrency*2)//4
    rng=random.Random(seed)
    selected=[]
    for family in range(4):
        remaining=[n for n,bodies in enumerate(_families(),10) if bodies[family] not in exclude]
        if len(remaining)<width:
            raise ValueError("input family exhausted")
        selected.append(rng.sample(remaining,width))
    values=[n for row in zip(*selected,strict=True) for n in row]
    return _gpu_bodies(seed,concurrency,values)


def remaining_rounds(concurrency,tune_rounds):
    """The four prompt families each draw from 80 possible values."""
    training=[gpu_trace(100+i,concurrency) for i in range(tune_rounds)]
    width=len(training[0])//4
    return min((80-len({identity(t["body"]) for batch in training for t in batch if t["id"]%4==kind}))//width
               for kind in range(4))


def draw(seen,concurrency):
    seed=secrets.randbits(63)
    work=gpu_trace(seed,concurrency,exclude=seen)
    keys={identity(job["body"]) for job in work}
    if len(keys)!=len(work) or not seen.isdisjoint(keys):
        raise ValueError("repeated held-out input")
    seen.update(keys)
    return seed,work


def wake_delays(ticks):
    """Seconds relative to phase origin. The last reading closes a partial interval."""
    if not ticks or any(type(t) not in (float,int) or not math.isfinite(t) or t<0 for t in ticks):
        raise ValueError("invalid host tick")
    intervals=[t-previous for previous,t in zip([0,*ticks[:-1]],ticks)]
    if intervals[-1]<0 or any(gap<.05-1e-7 for gap in intervals[:-1]):
        raise ValueError("invalid timing interval")
    return [max(0.,(gap-.05)*1000) for i,gap in enumerate(intervals) if i<len(intervals)-1 or gap>=.05]


def wake_covered(ticks,seconds):
    delays=wake_delays(ticks)
    return bool(len(delays)>=2 and ticks[-1]>=seconds and max(delays)<=950)


class WakeTimeline:
    """Include time before the cold worker process exists, without opening a device."""
    def __init__(self,origin):
        self.origin=origin
        self.ticks=[]
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.sample,daemon=True)

    def sample(self):
        previous=0.
        while True:
            remaining=max(0.,self.origin+previous+.05-time.perf_counter())
            if self.stop.wait(remaining):
                return
            mark=time.perf_counter()-self.origin
            if mark-previous>=.05:
                self.ticks.append(mark)
                previous=mark

    def __enter__(self):
        self.thread.start()
        return self

    def finish(self):
        if not self.stop.is_set():
            self.stop.set()
            self.thread.join()
            self.ticks.append(time.perf_counter()-self.origin)
        return self.ticks

    def __exit__(self,*exc):
        self.finish()


def run_phase(args, process, jobs, phase, start, port, key, *, wake=None):
    with (contextlib.nullcontext(wake) if wake else WakeTimeline(start)) as timer, Sample(process.pid) as sample:
        if phase == "cold":
            wait_ready(process, port, key, args.startup_timeout)
        ready = CLOCK()
        # Offers wait in the client when all connections are busy. Each
        # request still charges wait from its original scheduled arrival.
        with futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            results = [pool.submit(request, port, key, job, start, ready) for job in jobs]
            rows = [r.result() for r in results]
        finish = CLOCK()
        wall = finish-start
    # A status transition can include prompt work. It is not a measurement
    # of internal queuing. Preserve it separately from actual queue headers.
    for row in rows:
        progress = row.get("progress",[])
        interval = row.pop("native_queue_ms",None)
        if any(x[1]=="queued" and y[1]!="queued" for x,y in zip(progress,progress[1:])):
            row["queued_to_progress_ms"] = interval
    rss = max((r[1] for r in sample.readings), default=0)
    vram = max((r[2] for r in sample.readings), default=0)
    ticks = timer.finish()
    wake_ms = wake_delays(ticks)
    delay = distribution(wake_ms)
    covered = sample.covered(start, finish)
    eligible = bool(covered and wake_covered(ticks,wall) and 0 < rss <= args.ram_mib << 20
                    and 0 < vram <= args.vram_mib << 20
                    and delay["p99"] is not None and delay["p99"] <= args.host_ms)
    timely = sum(r["correct"] and r["e2e_ms"] <= r["budget_ms"] for r in rows)
    output = [r["output_tokens"] for r in rows]
    stamps = [start, *(r[0] for r in sample.readings)]
    gaps = [b-a for a, b in zip(stamps, stamps[1:])]
    return dict(phase=phase, samples=[[t-start,r,v] for t,r,v in sample.readings],
                wake_samples_ms=wake_ms, wake_ticks_s=ticks, elapsed_seconds=wall, load_seconds=ready-start, rows=rows, eligible=eligible,
                correct=sum(r["correct"] for r in rows), on_time=timely, credited=timely if eligible else 0,
                rejected=sum(r["status"] == "rejected" for r in rows), failures=sum(not r["correct"] for r in rows),
                sample_count=len(sample.readings), sample_coverage=covered, max_sample_gap_s=max(gaps, default=None),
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


class TemplateChanged(RuntimeError):
    """The benchmark comparator no longer has its frozen input encoding."""


def verify_template(path):
    try:
        if file_hash(path)==gpu_inputs.MATCHED_TEMPLATE:
            return
    except OSError as exc:
        raise TemplateChanged("missing comparator template") from exc
    raise TemplateChanged("comparator template changed")


class IncompleteShutdown(RuntimeError):
    """An earlier live process would contaminate the next measurement."""


@contextlib.contextmanager
def isolated_worker(args, arm, index, stage):
    key = secrets.token_hex(32)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LD_LIBRARY_PATH", "LANG")}
    env.update(CUDA_VISIBLE_DEVICES="0", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", DO_NOT_TRACK="1",
               VLLM_PLUGINS="gguf", PYTHONNOUSERSITE="1",
               VLLM_NO_USAGE_STATS="1", VLLM_API_KEY=key, REFLOW_WORKER_KEY=key,
               REFLOW_CONVERSATIONS=str(arm.slots), VLLM_HOST_IP="127.0.0.1")
    args.trial_dir = Path(tempfile.mkdtemp(dir=args.work, prefix=f"{stage}-{index}-{arm.name}-"))
    env.update(XDG_CACHE_HOME=str(args.trial_dir / "xdg"), CUDA_CACHE_PATH=str(args.trial_dir / "cuda"),
               TORCHINDUCTOR_CACHE_DIR=str(args.trial_dir / "inductor"),
               VLLM_CACHE_ROOT=str(args.trial_dir / "vllm"))
    if arm.engine == "vllm":
        try:
            gpu_inputs.write_template(args.tokenizer, args.trial_dir / "matched.jinja")
        except (OSError,ValueError) as exc:
            raise TemplateChanged("comparator template preparation failed") from exc
    with (args.trial_dir / "worker.log").open("xb") as log:
        process = subprocess.Popen(command(arm, args, port), stdout=log, stderr=log,
                                   stdin=subprocess.DEVNULL, env=env, start_new_session=True)
        try:
            yield process, port, key
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=25)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired as e:
                    raise IncompleteShutdown("worker survived termination") from e
            for _ in range(100):
                try:
                    os.killpg(process.pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(.1)
            else:
                raise IncompleteShutdown("worker group still active")
            if arm.engine == "vllm":
                verify_template(args.trial_dir / "matched.jinja")


def check_body(prompt):
    body = payload("chat", "fixed", prompt, limit=96)
    body.pop("enable_thinking")
    return dict(body, seed=11, top_p=1.0, chat_template_kwargs={"enable_thinking":False},
                stream_options={"include_usage":True})


def interruption_inputs(index,context):
    base = f"Interruption check {index}. " + "Local test. " * 32
    follow = check_body(base+"Write only the numbers 1 to 5, separated by commas.")
    return follow, (("prefill",check_body(base+"Check all numbers. "*min(500,context//6)+"What is twelve plus three?")),
                    ("decode",check_body(base+"Count from one to a hundred in words.")))


def interruption(args, arm, index):
    """Run reference and disconnect tests outside the scored process."""
    from .direct_integrity import check_completion, interrupt
    follow, interruptions = interruption_inputs(index,args.context)
    data = dict(integrity=arm.name, repeat=index, probe=identity(follow), checks=[], launches=[])
    begin = CLOCK()
    try:
        with isolated_worker(args, arm, index, "reference") as (worker, port, key):
            wait_ready(worker, port, key, args.startup_timeout)
            data["launches"].append("reference")
            reference = check_completion(port, key, follow)
            data["fresh"] = reference
        for boundary, body in interruptions:
            with isolated_worker(args, arm, index, "interrupt-"+boundary) as (worker, port, key):
                wait_ready(worker, port, key, args.startup_timeout)
                data["launches"].append(boundary)
                try:
                    position = interrupt(port, key, body, boundary)
                except ValueError as exc:
                    # vLLM does not expose Magnitude's partial-prefill progress.
                    # Keep this missing observation explicit, never infer it from a timer.
                    if boundary == "prefill" and str(exc) == "worker did not report the requested interruption boundary":
                        data["checks"].append(dict(boundary=boundary, missing=True))
                        continue
                    raise
                after = check_completion(port, key, follow)
                data["checks"].append(dict(boundary=boundary, observed=position, after=after))
                if after != reference:
                    raise ValueError("integrity mismatch")
    except Exception as exc:
        data["failure"] = type(exc).__name__
    data["seconds"] = CLOCK()-begin
    return data


def run_pair(args, arm, jobs, index, stage):
    """Direct serving endpoints only. Keep policy tuning outside held-out runs."""
    phases, issue, abort = [], None, False
    args.trial_dir = None
    before = after = capture = None
    monitoring = {}
    setup = None
    pair_begin = CLOCK()
    try:
        before = device()["used"]
        begin = CLOCK()
        setup = begin-pair_begin
        with contextlib.ExitStack() as stack:
            with WakeTimeline(begin) as wake:
                process, port, key = stack.enter_context(isolated_worker(args, arm, index, stage))
                phases.append(run_phase(args, process, jobs, "cold", begin, port, key, wake=wake))
            phases.append(run_phase(args, process, jobs, "warm", CLOCK(), port, key))
    except Exception as exc:
        issue = type(exc).__name__
        abort = isinstance(exc, (IncompleteShutdown,TemplateChanged))
        if before is None:
            monitoring["before"] = issue
        for phase in ("cold", "warm")[len(phases):]:
            phases.append(dict(phase=phase, eligible=False, credited=0, correct=0, rejected=0, on_time=0, failures=len(jobs),
                               rows=[dict(id=j["id"],status="unavailable",correct=False,
                                          budget_ms=j["budget_ms"],e2e_ms=None) for j in jobs]))
    # Preserve the offers if sampling fails after the last response. The
    # difference across a process exit is not storage released by eviction.
    try:
        after = device()["used"]
    except Exception as exc:
        monitoring["after"] = type(exc).__name__
    if arm.capture and args.trial_dir:
        try:
            capture = capture_report(args.trial_dir / "worker.log")
        except (OSError,ValueError) as exc:
            monitoring["capture"] = type(exc).__name__
    if monitoring or issue or abort:
        issue = issue or "MonitorFailure"
        for p in phases:
            p.update(eligible=False,credited=0)
    return dict(arm=arm.name,stage=stage,index=index,workload=identity(jobs),phases=phases,
                device_used_before=before,device_used_after=after,observation_errors=monitoring,
                initial_observation_s=setup,elapsed_seconds=CLOCK()-pair_begin,
                error=issue,abort=abort,capture_log=capture)


def emit_pair(emit, pair):
    emit(pair)
    if pair["abort"]:
        if pair["error"]=="TemplateChanged":
            raise TemplateChanged("comparator integrity failure, retained observations")
        raise IncompleteShutdown("worker group still active, retained observations")


def tokenizer_identity(path):
    if path.is_symlink() or not path.is_dir() or not (path / "tokenizer.json").is_file():
        raise ValueError("provide a local data-only tokenizer directory")
    files = {}
    for item in sorted(path.iterdir()):
        if (not item.is_file() or item.is_symlink() or item.suffix not in (".json", ".txt", ".model", ".jinja")
                or item.name.startswith(".")):
            raise ValueError("unexpected tokenizer asset")
        if item.suffix == ".json":
            def metadata(fields):
                if any(key in {"auto_map", "trust_remote_code", "custom_code", "python_module"}
                       and not (item.name == "tokenizer.json" and type(value) is int)
                       for key, value in fields):
                    raise ValueError("model-supplied executable code refused")
                return dict(fields)
            config = json.loads(item.read_bytes(), object_pairs_hook=metadata)
            if item.name == "config.json" and config.get("model_type") != "qwen3_5":
                raise ValueError("expected original Qwen3.5 configuration")
        files[item.name] = file_hash(item)
    return identity(files)


def select(tuned, candidates):
    scored = []
    for arm in candidates:
        pairs = [x for x in tuned if x["arm"] == arm.name]
        phases = [p for x in pairs for p in x["phases"]]
        if (not phases or any(x["error"] for x in pairs) or not all(p["eligible"] for p in phases)
                or not any(r["status"] == "complete" for p in phases for r in p["rows"])):
            # A configuration rejecting everything has no demonstrated
            # serving path. Keep the failures but never tune toward it.
            continue
        scored.append(((sum(p["credited"] for p in phases), sum(p["correct"] for p in phases),
                        -sum(x["elapsed_seconds"] for x in pairs)), arm))
    return max(scored, key=lambda pair: pair[0])[1] if scored else None


def comparators(arms):
    return {
        "stock": [a for a in arms if a.engine == "stock"],
        "reflow": [a for a in arms if a.engine == "reflow"],
        "vllm-eager": [a for a in arms if a.engine == "vllm" and a.capture is False],
        "vllm-compiled": [a for a in arms if a.engine == "vllm" and a.capture is None],
        "vllm-graphs": [a for a in arms if a.engine == "vllm" and a.capture],
        "vllm-simple": [a for a in arms if a.engine == "vllm" and a.capture is False and not a.prefix],
        "vllm-joint": [a for a in arms if a.engine == "vllm" and a.capture and a.prefix],
    }


def finalists(arms,tuning):
    """Select once, then keep the matching control or record it as unavailable."""
    winners={label:select(tuning,choices) for label,choices in comparators(arms).items()}

    def eligible(**features):
        options=[a for a in arms if all(getattr(a,k)==v for k,v in features.items())]
        if len(options)!=1:
            raise ValueError("control is missing or ambiguous in the frozen grid")
        return select(tuning,options)

    winners["vllm-best"]=select(tuning,[a for a in arms if a.engine=="vllm"])
    winners["stock-default"]=select(tuning,[arms[0]])
    winners["reflow-default"]=eligible(engine="reflow",prefill=0,slots=1)
    stock=winners["stock"]
    winners["reflow-at-stock"]=(eligible(engine="reflow",slots=1,prefill=stock.prefill) if stock else None)
    ref=winners["vllm-joint"]
    controls={"joint-compiled":dict(capture=None),"joint-eager":dict(capture=False),
              "joint-no-prefix":dict(prefix=False),"joint-neither":dict(capture=None,prefix=False)}
    if ref:
        for field in ("prefill","slots","kv_bytes"):
            [other]={getattr(a,field) for a in arms if a.engine=="vllm"}-{getattr(ref,field)}
            controls["joint-other-"+field]={field:other}
    else:
        controls.update({"joint-other-"+k:{} for k in ("prefill","slots","kv_bytes")})
    for label,overrides in controls.items():
        winners[label]=eligible(**(asdict(ref)|overrides)) if ref else None
    return winners


def holdout_order(selections):
    return list(dict.fromkeys(filter(None,selections.values())))


def run(args):
    arms = grid(args.concurrency, args.kv_mib<<20)
    if args.rounds>remaining_rounds(args.concurrency,args.tune_rounds):
        raise ValueError("too few unseen input values for the requested test rounds")
    gpu = device()
    from tools.offline_codex import isolation
    if not isolation():
        raise RuntimeError("run inside a disconnected Linux network namespace with only loopback")
    if args.vram_mib << 20 > gpu["capacity"]:
        raise ValueError("requested device budget exceeds hardware")
    tokenizer = tokenizer_identity(args.tokenizer)
    if tokenizer != gpu_inputs.TOKENIZER_SHA:
        raise ValueError("tokenizer pin mismatch")
    adapter = gpu_inputs.sources()
    maps = gpu_inputs.check(args.weights,args.projector,args.tokenizer,adapter)
    if file_hash(args.stock)==file_hash(args.reflow):
        raise ValueError("identical worker binaries cannot establish a matched comparison")
    args.work.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.work.stat().st_mode & 0o077:
        raise ValueError("use private worker log directory")
    known = json.loads((ROOT / "runtime/lock.json").read_text())
    if known["magnitude"]["commit"] != ENGINE_SHA:
        raise ValueError("runtime lock changed")
    meta = dict(weights=file_hash(args.weights), tokenizer=tokenizer, loader=gpu_inputs.pins(*maps),
                stock=file_hash(args.stock), reflow=file_hash(args.reflow), gpu=gpu, vllm=VLLM,
                magnitude_pin=ENGINE_SHA, context=args.context, concurrency=args.concurrency,
                vllm_template=gpu_inputs.MATCHED_TEMPLATE,
                grid=[asdict(a) | {"name": a.name} for a in arms], host_limit_ms=args.host_ms,
                cache_ceiling=args.kv_mib << 20, sampling_gap_s=1.0,
                vram_limit_mib=args.vram_mib, ram_limit_mib=args.ram_mib, rounds=args.rounds,
                tuning_repeats=args.tune_rounds, kernel_budget_s=args.tuning_seconds,
                integrity_repeats=3, initial_state="new process and empty disk kernel directories",
                harness=file_hash(Path(__file__)), os=platform.release(), cpu_count=os.cpu_count())
    with args.output.open("x") as f:
        def emit(obj):
            print(json.dumps(obj, allow_nan=False, separators=(",", ":")), file=f, flush=True)
        emit({"configuration": meta, "id": identity(meta)})
        tuning = []
        seen = set()
        for i in range(args.tune_rounds):
            jobs = gpu_trace(100+i, args.concurrency)
            seen.update(identity(t["body"]) for t in jobs)
            emit({"tune_seed": 100+i, "jobs": jobs})
            for arm in arms[::(-1 if i % 2 else 1)]:
                pair = run_pair(args, arm, jobs, i, "tune")
                tuning.append(pair)
                emit_pair(emit,pair)
        winners = finalists(arms,tuning)
        emit({"frozen": {k: a.name if a else None for k, a in winners.items()},
              "tuning_seconds": sum(x["elapsed_seconds"] for x in tuning)})
        os.fsync(f.fileno())
        if not winners["stock"] or not winners["reflow"] or not any(
                a and a.engine == "vllm" for a in winners.values()):
            raise RuntimeError("no matched eligible comparator, retaining failed trials")
        ordered = holdout_order(winners)
        for arm in ordered:
            for index in range(meta["integrity_repeats"]):
                check = interruption(args, arm, index)
                emit(check)
                if check.get("failure"):
                    raise RuntimeError("integrity control failed, stopping before held-out traffic")
        for i in range(args.rounds):
            seed, jobs = draw(seen, args.concurrency)
            emit({"held_out_seed": seed, "jobs": jobs})
            for arm in ordered[::(-1 if i % 2 else 1)]:
                emit_pair(emit,run_pair(args, arm, jobs, i, "test"))
        stable = (isolation() and gpu_inputs.sources()==adapter and file_hash(args.projector)==meta["loader"]["projector"]
                  and file_hash(args.weights) == meta["weights"] and tokenizer_identity(args.tokenizer) == meta["tokenizer"]
                  and file_hash(args.stock) == meta["stock"] and file_hash(args.reflow) == meta["reflow"])
        emit({"finished": True, "artifacts_unchanged": stable, "promotion": False,
              "review_needed": ["exact rendered prompt token IDs", "effective cache dtype",
                                "effective captures and allocator ownership", "server queue breakdown",
                                "partial prefill where unobserved", "logit and KV state agreement"]})
    from .gpu_report import summarize
    result = summarize(list(map(json.loads, args.output.read_bytes().splitlines())))
    args.output.with_suffix(".summary.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for field in ("stock", "reflow", "weights", "projector", "tokenizer", "work", "output"):
        ap.add_argument("--"+field, type=lambda s: Path(s).absolute(), required=True)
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
    if not math.isfinite(args.host_ms) or min(args.ram_mib, args.vram_mib, args.host_ms,
                                              args.tuning_seconds, args.startup_timeout) <= 0:
        ap.error("positive budgets required")
    if args.context < 1024 or args.rounds < 5 or args.tune_rounds < 2:
        ap.error("minimum 1024 context, 5 paired rounds, 2 tuning rounds")
    run(args)


if __name__ == "__main__":
    main()
