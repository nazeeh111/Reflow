"""Real request traces, protocol checks and read-only agent exercise on isolated Linux."""
from __future__ import annotations

import argparse
import asyncio
import http.client
import json
import os
import platform
import secrets
import socket
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

from reflow.client import status_at, post
from reflow.engine import launch
from reflow.models import Library, digest, private_dir, token
from reflow.plan import Workload
from research.conformance import check
from research.measure import identity
from research.memory import snapshot
from research.protocols import PATHS, decode, payload
from .offline_codex import exercise, isolation

clock = time.perf_counter
DIRECT_TUNING_SECONDS = 2
UPSTREAM=("stock","quiet","default","unsampled")


def upstream_control(cmd, env, mode):
    """Only for synthetic benchmarks run inside a disposable network namespace."""
    if mode not in UPSTREAM:
        raise ValueError("expected upstream research control")
    label="quiet" if mode=="quiet" else "stock"
    cmd[0]=str(Path(f"build/{label}-magnitude-engine").resolve(strict=True))
    for name in ("REFLOW_WORKER_KEY","REFLOW_CONVERSATIONS","OTEL_TRACES_SAMPLER"):
        env.pop(name,None)
    if mode=="unsampled":
        env["OTEL_TRACES_SAMPLER"]="always_off"
    if mode in ("stock","quiet"):
        # Preserve the earlier studies' explicit, closed local endpoint.
        cmd+=["--telemetry","http://127.0.0.1:9/v1/traces"]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def get(port, key, path):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=4)) as client:
        client.request("GET", path, headers={"Authorization": "Bearer "+key} if key else {})
        response = client.getresponse()
        data = response.read()
        return response.status, json.loads(data or b"{}") if response.status == 200 else {}


@contextmanager
def server(home, name, mode, context, slots, prefill=256, threads=None, timeout=900, tuning=None,
           cache_root=None, on_started=None, exact_cache=None, queue=8, queue_order="fifo", portable=False,
           bin_dir=None, tuning_trace=None, on_ready=None, greedy_plan=None):
    """Start a single verified backend for direct comparison or through the gateway."""
    if not isolation():
        raise RuntimeError("tests must run with only the loopback interface")
    lib = Library(home)
    info = lib.load(name)
    port = free_port()
    work = Workload(context, slots, prefill)
    secret = token(home)
    output = home / f"startup-{mode}.log"
    if (portable or bin_dir) and mode != "product":
        raise ValueError("worker selection requires the application gateway")
    if mode == "product":
        module = "tools.agent_diagnostic" if os.environ.get("REFLOW_PUBLIC_TEST") == "1" and os.environ.get("EXPERIMENT") == "guided" else "reflow"
        if greedy_plan is not None:
            if (os.environ.get("REFLOW_PUBLIC_TEST") != "1" or
                    os.environ.get("EXPERIMENT") not in ("codex-greedy-a", "codex-greedy-b", "codex-matched-a", "codex-matched-b")):
                raise ValueError("isolated planner study required")
            module = "research.greedy_gateway"
        cmd = [sys.executable, "-m", module, "--home", str(home), "serve", name, "--port", str(port),
               "--context", str(context), "--concurrency", str(slots), "--prefill", str(prefill),
               "--queue", str(queue), "--queue-order", queue_order]
        if bin_dir:
            cmd.extend(["--bin-dir",str(bin_dir)])
        if portable:
            cmd.append("--portable")
        if threads is not None:
            cmd += ["--threads", str(threads)]
        if tuning is not None:
            cmd += ["--tuning-seconds", str(tuning)]
        env = dict(os.environ, REFLOW_DIAGNOSTICS="1", PYTHONUNBUFFERED="1")
        if greedy_plan is not None:
            env["REFLOW_GREEDY_PLAN"] = str(greedy_plan.resolve())
    else:
        if info["engine"] != "magnitude" or mode not in (*UPSTREAM,"reflow"):
            raise ValueError("a stock comparison requires exactly the Magnitude-compatible file")
        cmd, env = launch(home, info, work, "cpu", home/"server.key", port, threads=threads,
                          tuning_seconds=tuning)
        cache = (private_dir(exact_cache) if exact_cache is not None else
                 private_dir((cache_root or home) / f"cache-{mode}-{slots}-{prefill}-{threads}-{tuning}"))
        cmd[cmd.index("--cache-dir")+1] = str(cache)
        if mode in UPSTREAM:
            upstream_control(cmd,env,mode)
    if tuning_trace is not None:
        if mode!="reflow" or tuning_trace.parent!=home or tuning_trace.exists():
            raise ValueError("a tuning trace requires a fresh private diagnostic path")
        cmd.extend(["--tuning-trace",str(tuning_trace)])
    started = clock()
    with output.open("wb") as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                                start_new_session=True)
    try:
        if on_started:
            on_started(proc.pid)
        while proc.poll() is None and clock()-started < timeout:
            try:
                status, body = get(port, secret, "/v1/models")
                if status == 200 and body["data"][0]["id"] == name:
                    break
            except (OSError, EOFError, http.client.HTTPException, ValueError, KeyError, IndexError):
                pass
            time.sleep(.25)
        else:
            # CI inputs are public test prompts. Never publish raw worker logs.
            for path in (output, home / "startup-worker.log"):
                if path.exists():
                    for line in path.read_text(errors="replace").splitlines()[-12:]:
                        if secret not in line and not any(s in line.lower() for s in ("token=", "secret", "bearer", "key=")):
                            print(line[:420], file=sys.stderr)
            raise RuntimeError(f"{mode} failed readiness with exit {proc.poll()}")
        ready_at = clock()
        readiness = ready_at-started
        if on_ready is not None:
            on_ready(proc.pid, ready_at)
        if mode not in UPSTREAM and get(port, "", "/v1/models")[0] != 401:
            raise RuntimeError("unauthenticated access unexpectedly succeeded")
        yield port, secret, proc.pid, readiness
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def cpu_name():
    lines = Path("/proc/cpuinfo").read_text().splitlines()
    return next((line.partition(":")[2].strip() for line in lines if line.startswith("model name")), "unknown")


def trace(port, secret, name):
    # This small development request is distinct from the held-out corpus.
    body = payload("chat", name, "Return only the number of hours in two days.", limit=64)
    body.update(enable_thinking=False, stream_options={"include_usage": True})
    start = clock()
    steps, events, reading, usage, timings = [], [], None, {}, {}
    for event in post(port, secret, PATHS["chat"], body, timeout=180, progress=True):
        events.append(event)
        elapsed = (clock()-start)*1000
        if not isinstance(event, dict):
            break
        if "progress" in event:
            steps.append([elapsed, event["progress"]])
        if event.get("timings"):
            timings = event["timings"]
        if event.get("usage"):
            usage = event["usage"]
        if reading is None and any((c.get("delta") or {}).get("content") for c in event.get("choices", [])):
            reading = elapsed
    total = (clock()-start)*1000
    result = decode(events, "chat")
    return dict(prompt=body, first_visible_ms=reading, elapsed_ms=total, phases=steps, usage=usage,
                timings=timings, output=result["text"], correct=result["text"].strip() == "48")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model")
    ap.add_argument("--home", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--codex", type=Path)
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--guided", action="store_true", help="separate test naming the read command")
    ap.add_argument("--product-tuning", type=int, help="kernel budget for a product-only check")
    ap.add_argument("--direct", action="store_true", help="trace both direct engines at the short tuning budget")
    ap.add_argument("--context", type=int, default=32768)
    args = ap.parse_args()
    home = private_dir(args.home.resolve())
    info = Library(home).load(args.model)
    if not isolation():
        raise RuntimeError("external network interfaces present")
    modes = ("stock", "reflow", "product") if args.baseline else ("product",)
    if args.direct:
        modes = ("stock", "reflow")
    failed = []
    with args.output.open("x") as f:
        def emit(record):
            print(json.dumps(record, sort_keys=True, ensure_ascii=True), file=f, flush=True)
            print(json.dumps(record, sort_keys=True, ensure_ascii=True)[:1200], flush=True)
        emit(dict(platform=platform.release(), hardware=cpu_name(), cpu_count=os.cpu_count(),
                  weights=info["sha256"], architecture=info["architecture"], engine=info["engine"],
                  backend="cpu", network="Linux loopback only", context=args.context, concurrency=1,
                  model=args.model, runner_commit=os.environ.get("REFLOW_REVISION")))
        for mode in modes:
            try:
                tuning = DIRECT_TUNING_SECONDS if args.direct else args.product_tuning
                with server(home, args.model, mode, args.context, 1, tuning=tuning) as (port, key, pid, startup):
                    emit(dict(mode=mode, startup_seconds=startup, authenticated=mode != "stock",
                              tuning_seconds=tuning, memory=snapshot(get, port, key) if mode != "product" else None))
                    for phase in ("first", "repeat"):
                        try:
                            record = trace(port, key, args.model)
                            emit(dict(mode=mode, phase=phase, **record,
                                      memory=snapshot(get, port, key) if mode != "product" else None))
                            if not record["correct"]:
                                failed.append(mode+"-"+phase)
                        except Exception as e:
                            emit(dict(mode=mode, phase=phase, error=type(e).__name__, detail=str(e)[:240]))
                            failed.append(mode+"-"+phase)
                    if mode != "product":
                        continue
                    state = status_at(port, key)
                    emit({k: v for k, v in state.items() if k != "session"})
                    if state["sha256"] != info["sha256"]:
                        raise RuntimeError("served weight mismatch")
                    for proto, path in PATHS.items():
                        for kind in ("text", "schema", "tools", "cancel"):
                            before = status_at(port, key)["counters"]
                            error = None
                            seen = []
                            def probe(body):
                                with closing(post(port, key, path, body, timeout=180)) as response:
                                    for event in response:
                                        seen.append(event)
                                        yield event
                            try:
                                check(probe, proto, args.model, kind)
                            except Exception as e:
                                error = type(e).__name__ + " " + str(e)[:180]
                                if os.environ.get("REFLOW_PUBLIC_TEST") == "1":
                                    # Synthetic protocol probes only. Do not collect agent traffic.
                                    print("Probe", proto, kind, json.dumps(seen, ensure_ascii=True)[:9000], flush=True)
                            after = status_at(port, key)["counters"]
                            delta = after["cancelled"]-before["cancelled"]
                            if kind == "cancel" and delta < 1 and not error:
                                error = "worker finished before disconnect could be observed"
                            emit(dict(test=kind, protocol=proto, passed=error is None, failure=error,
                                      observed_cancellations=delta))
                            if error:
                                failed.append(proto+"-"+kind)
                    if args.codex:
                        expected = (args.codex.parent/"verified.sha256").read_text().strip()
                        agent = exercise(home, args.model, port, args.codex.resolve(), private_dir(home/"agent"), 420,
                                         trusted_sha256=expected, guided=args.guided)
                        emit(dict(test="disconnected-codex", **agent))
                        if os.environ.get("REFLOW_PUBLIC_TEST") == "1":
                            for line in (home / "startup-product.log").read_text(errors="replace").splitlines():
                                if line.startswith("CLIENT_EVENTS "):
                                    print(line[:600], flush=True)
                        if not agent["correct"]:
                            failed.append("disconnected-codex")
            except Exception as e:
                emit(dict(mode=mode, error=type(e).__name__, detail=str(e)[:300]))
                failed.append(mode+"-startup")
        emit(dict(failures=failed, network_still_isolated=isolation()))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
