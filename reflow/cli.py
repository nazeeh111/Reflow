"""Public entry point shared with the desktop."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import secrets
import sys
import threading
from http.client import HTTPException
from dataclasses import asdict
from pathlib import Path

from . import __version__, agent, client, conformance, guidance
from .engine import worker, executable, check_tuning, select_backend
from .models import CATALOG, MiB, Library, private_dir, token, digest
from .plan import Workload, available_ram, gpu_info, local_plan
from .server import Gateway, endpoint, serve


def home_dir():
    return Path(os.environ.get("REFLOW_HOME", Path.home() / ".reflow")).expanduser().absolute()


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


def describe(home, name, work, device, ram=None, vram=None, download=False, threads=None, batch_threads=None, bin_dir=None, tuning_seconds=None, queue=8, queue_order="fifo", portable=False, *, read_memory=True):
    library = Library(home)
    if download and name not in CATALOG:
        raise ValueError("download requires a catalog entry")
    download = not library.path(name).exists()
    if download:
        if name not in CATALOG:
            raise ValueError("choose an installed model or catalog entry")
        spec = CATALOG[name]
    else:
        spec = library.load(name)
    spec = select_backend(spec,device,portable)
    check_tuning(spec["engine"], tuning_seconds)
    result = local_plan(spec, work, device, home, ram, vram, download,
                        partial_bytes=library.staged(name) if download else 0, read_memory=read_memory)
    worker_sha = None
    calibration = home / "calibration.json"
    if calibration.is_file() and not calibration.is_symlink() and calibration.stat().st_size <= 1 << 20:
        try:
            previous = json.loads(calibration.read_bytes())
            worker_sha = digest(executable(spec["engine"], bin_dir))
        except (ValueError, OSError):
            previous, worker_sha = {}, None
        if (isinstance(previous, dict) and previous.get("calibration_version") == client.CALIBRATION_VERSION
                and previous.get("sha256") == spec["sha256"] and previous.get("workload") == asdict(work)
                and previous.get("device") == device and previous.get("engine") == spec["engine"]
                and previous.get("threads") == threads and previous.get("batch_threads") == batch_threads
                and previous.get("tuning_seconds") == tuning_seconds
                and previous.get("queue") == queue and previous.get("queue_order") == queue_order
                and worker_sha and previous.get("worker_sha256") == worker_sha):
            result["calibration"] = previous.get("timing")
    observed = None
    custom_worker = bin_dir is not None or bool(os.environ.get("REFLOW_BIN"))
    if (threads is None and batch_threads is None and tuning_seconds is None and queue==8
            and queue_order=="fifo" and not custom_worker):
        observed = guidance.tool_observation(spec,work,device)
    # A specific optional Linux launch was measured. Check the installed engine
    # before offering it, even for a model that has not been downloaded.
    if (sys.platform == "linux" and not custom_worker and guidance.tested_tool_profile(spec, work, device)
            and tuning_seconds in (None, 2) and threads is None and batch_threads is None
            and queue == 8 and queue_order == "fifo"):
        try:
            worker_sha = worker_sha or digest(executable("magnitude"))
        except (ValueError, OSError):
            worker_sha = None
        if guidance.tool_hint(sys.platform, worker_sha, spec, work, device, tuning_seconds=2) == "separate":
            result["tool_settings"] = dict(tuning_seconds=2, tool_hint="separate", worker_sha256=worker_sha)
            if tuning_seconds == 2:
                observed = dict(summary="Linux CPU trial with this hint · 360/360 correct on short tool requests.",
                                source="docs/guidance.md", engine="magnitude", requests_per_job=180,
                                scope="Two Linux jobs. Required integer calls only. No Codex or speed claim.")
    return {"name": name, "sha256": spec["sha256"], "engine": spec["engine"],
            "tool_observation": observed,
            "license": spec["license"], "tuning_seconds": tuning_seconds,
            "agent_observation": None if custom_worker or spec.get("portable") else guidance.observation(spec["sha256"]), **result}


async def run_server(home, name, work, device="cpu", host="127.0.0.1", port=9527,
                     cert=None, tls_key=None, queue=8, bin_dir=None, threads=None, batch_threads=None,
                     stop=None, ready=emit, allow_unknown=False, tuning_seconds=None, queue_order="fifo", portable=False):
    tls = endpoint(host, port, cert, tls_key)
    info = await asyncio.to_thread(Library(home).load, name)
    info = select_backend(info,device,portable)
    check_tuning(info["engine"], tuning_seconds)
    plan = local_plan(info, work, device, home)
    if plan["fit"] == "over-budget" or (plan["fit"] == "unknown" and not allow_unknown):
        raise ValueError("cannot admit workload: " + ", ".join(plan["reasons"]))
    if stop is None:
        stop = threading.Event()
    key = token(home)
    worker_sha = await asyncio.to_thread(digest, executable(info["engine"], bin_dir))
    async with worker(home, info, work, device, bin_dir, threads, batch_threads, stop=stop,
                      tuning_seconds=tuning_seconds) as state:
        process, worker_port, worker_key, startup = state
        hint = guidance.tool_hint(sys.platform, worker_sha, info, work, device, threads=threads,
                                  batch_threads=batch_threads, tuning_seconds=tuning_seconds)
        identity = dict(worker_sha256=worker_sha, session=secrets.token_hex(10), model=name, engine=info["engine"], sha256=info["sha256"], device=device,
                        repeat_hint=hint is not None, tool_hint=hint,
                        workload=asdict(work), startup_seconds=startup, threads=threads,
                        batch_threads=batch_threads, tuning_seconds=tuning_seconds, queue_order=queue_order, queue=queue)
        gateway = Gateway(name, info["engine"], key, worker_key, worker_port, work.concurrency,
                          queue, identity=identity, queue_order=queue_order)
        await serve(gateway, process, host, port, tls, stop,
                    lambda p: ready(dict(identity, host=host, port=p, tls=bool(tls))))


def parser():
    root = argparse.ArgumentParser(prog="reflow", description="Local inference for coding agents.")
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--home", type=Path, default=home_dir(), help="private model and profile directory")
    commands = root.add_subparsers(dest="cmd", required=True)
    commands.add_parser("catalog", help="show licensed catalog and content pins without connecting")
    commands.add_parser("list", help="verify and list installed models")
    commands.add_parser("desktop", help="open the local desktop")
    commands.add_parser("key", help="print the local client key to your terminal")
    add = commands.add_parser("import", help="verify and register a licensed GGUF")
    add.add_argument("name")
    add.add_argument("file", type=Path)
    add.add_argument("--sha256", required=True)
    add.add_argument("--accept-license", required=True, metavar="LICENSE_ID")
    for verb in ("compare", "plan", "fetch", "serve", "calibrate", "chat", "connect"):
        if verb in ("compare", "plan"):
            label = "compare the catalog" if verb == "compare" else "check one model"
            cmd = commands.add_parser(
                verb, help=f"{label} against a local memory budget",
                description=(f"Offline estimate to {label}. Signed margins are bytes after reserves. "
                             "The slot and context limits each change one input at a time."))
        else:
            cmd = commands.add_parser(verb)
        if verb != "compare":
            cmd.add_argument("name", **({"choices": sorted(CATALOG)} if verb == "fetch" else {}))
        if verb in ("compare", "plan", "fetch", "serve", "calibrate"):
            cmd.add_argument("--context", type=int, default=32768 if verb == "compare" else 4096,
                             help="tokens per conversation, including output")
            cmd.add_argument("--concurrency", type=int, default=1)
            cmd.add_argument("--prefill", type=int, default=256)
            cmd.add_argument("--reserve-mib", type=int, default=1024)
            cmd.add_argument("--device", choices=("cpu", "metal", "cuda"), default="cpu")
        if verb in ("plan","serve","fetch"):
            cmd.add_argument("--portable",action="store_true",
                             help="explicitly use the bundled llama.cpp CPU worker on the same weights")
        if verb in ("compare","plan"):
            cmd.add_argument("--ram-mib", type=int, help="override available host RAM, before reserve")
            cmd.add_argument("--vram-mib", type=int, help="override free CUDA memory, before reserve")
        if verb in ("fetch", "serve"):
            cmd.add_argument("--allow-unknown", action="store_true", help="allow missing memory telemetry only")
        if verb == "fetch":
            cmd.add_argument("--accept-license", required=True, metavar="LICENSE_ID")
        if verb in ("serve", "calibrate", "chat", "connect"):
            cmd.add_argument("--port", type=int, default=9527)
        if verb == "serve":
            cmd.add_argument("--host", default="127.0.0.1")
            cmd.add_argument("--cert")
            cmd.add_argument("--tls-key")
        if verb in ("plan", "serve"):
            cmd.add_argument("--queue", type=int, default=8)
            cmd.add_argument("--queue-order", choices=("fifo", "deadline"), default="fifo",
                             help="optional ordering by X-Reflow-Target-Ms, never interrupts live work")
        if verb in ("plan", "serve"):
            cmd.add_argument("--bin-dir", type=Path, help="trusted directory of built engines")
            cmd.add_argument("--threads", type=int)
            cmd.add_argument("--tuning-seconds", type=int, help="Magnitude kernel search budget, 1..300 s")
            cmd.add_argument("--batch-threads", type=int, help="llama.cpp prefill threads")
        if verb == "calibrate":
            cmd.add_argument("--rounds", type=int, default=3,
                             help="rounds per format. Qwen3 0.6B on CPU also tests JSON if all text answers have unexpected formatting")
        if verb == "chat":
            cmd.add_argument("prompt")
            cmd.add_argument("--max-tokens", type=int, default=128)
    check = commands.add_parser("check", help="replay local mixed API requests and verify cancellation")
    check.add_argument("name")
    check.add_argument("--port", type=int, default=9527)
    commands.add_parser("disconnect", help="undo a Reflow-managed Codex connection")
    run = commands.add_parser("codex", help="run one isolated, read-only Codex task")
    run.add_argument("task")
    return root


def dispatch(a):
    if a.cmd == "catalog":
        return emit(CATALOG)
    home = private_dir(a.home.expanduser().absolute())
    lib = Library(home)
    if a.cmd == "desktop":
        from .desktop import main
        return main(home)
    if a.cmd == "list":
        return emit([lib.load(d.name) for d in sorted(lib.root.iterdir())
                     if not d.is_symlink() and (d / "model.gguf").is_file()])
    if a.cmd == "import":
        return emit(lib.install(a.name, a.accept_license, a.sha256, a.file))
    if a.cmd == "key":
        print(token(home))
        return
    if a.cmd in ("compare", "fetch", "plan", "serve", "calibrate"):
        work = Workload(a.context, a.concurrency, a.prefill, a.reserve_mib * MiB)
    if a.cmd == "compare":
        ram = available_ram() if a.ram_mib is None else a.ram_mib * MiB
        vram = None if a.vram_mib is None else a.vram_mib * MiB
        if a.device == "cuda" and vram is None:
            vram = (gpu_info() or {}).get("free")
        # One snapshot for all candidates, even if the inventory was unavailable.
        plans = [describe(home, name, work, a.device, ram, vram, read_memory=False) for name in CATALOG]
        # Check an installed candidate, without starting a process or treating
        # the digest of a historical CPU sample as the local executable.
        for plan in plans:
            sample=plan.get("agent_observation") or {}
            if not sample.get("observed_worker_sha256") or a.device!="cpu":
                continue
            try:
                binary=executable(plan["engine"])
            except FileNotFoundError:
                continue  # A source-only comparison can show pre-installation advice.
            except OSError:
                plan["worker_sha256"]=None
            else:
                try:
                    plan["worker_sha256"]=digest(binary)
                except OSError:
                    plan["worker_sha256"]=None
        return emit(guidance.compare(plans, work, a.device))
    if a.cmd == "plan":
        return emit(describe(home, a.name, work, a.device,
                             None if a.ram_mib is None else a.ram_mib * MiB,
                             None if a.vram_mib is None else a.vram_mib * MiB,
                             threads=a.threads, batch_threads=a.batch_threads, bin_dir=a.bin_dir,
                             tuning_seconds=a.tuning_seconds, queue=a.queue, queue_order=a.queue_order, portable=a.portable))
    if a.cmd == "fetch":
        result = describe(home, a.name, work, a.device, download=True,portable=a.portable)
        emit(result)
        if result["fit"] == "over-budget" or result["fit"] == "unknown" and not a.allow_unknown:
            raise ValueError("download stopped by preflight")
        return emit(lib.install(a.name, a.accept_license, CATALOG[a.name]["sha256"]))
    if a.cmd == "serve":
        stop = threading.Event()
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
        return asyncio.run(run_server(home, a.name, work, a.device, a.host, a.port, a.cert,
                                      a.tls_key, a.queue, a.bin_dir, a.threads, a.batch_threads,
                                      stop=stop, allow_unknown=a.allow_unknown, tuning_seconds=a.tuning_seconds,
                                      queue_order=a.queue_order, portable=a.portable))
    if a.cmd == "calibrate":
        return emit(client.calibrate(home, a.port, lib.load(a.name), work, a.device, a.rounds))
    if a.cmd == "check":
        report = conformance.local_check(home,a.name,a.port)
        emit(report)
        return 0 if report["passed"] else 1
    if a.cmd == "chat":
        for piece in client.chat(a.port, token(home), a.name, a.prompt, a.max_tokens):
            print(piece, end="", flush=True)
        print()
    if a.cmd == "connect":
        lib.load(a.name)
        agent.setup(home, a.name, a.port)
        emit({"profile": "isolated", "client": "codex", "port": a.port, "model": a.name})
    if a.cmd == "disconnect":
        agent.undo(home)
        emit({"disconnected": True})
    if a.cmd == "codex":
        return agent.execute(home, a.task)


def main():
    try:
        return dispatch(parser().parse_args())
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError, EOFError, KeyError, HTTPException) as exc:
        print(f"reflow: {exc}", file=sys.stderr)
        return 1
