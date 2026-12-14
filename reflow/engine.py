"""Manage one pinned worker. Never choose another model on failure."""
from __future__ import annotations

import asyncio
import json
import os
import socket
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from .models import Library, atomic_write, private_dir, regular, token
from .guidance import tested_tool_profile


def executable(engine, directory=None):
    directory = directory or os.environ.get("REFLOW_BIN")
    root = Path(directory).expanduser() if directory else Path(__file__).resolve().parent / "bin"
    name = {"magnitude": "reflow-engine", "llama": "llama-server"}[engine]
    path = root / (name + (".exe" if os.name == "nt" else ""))
    try:
        path.lstat()
    except FileNotFoundError as exc:
        if root.is_symlink():
            raise OSError("worker directory is unavailable") from exc
        raise FileNotFoundError(f"{path.name} missing. Build workers and set REFLOW_BIN to the trusted bin directory.") from exc
    if not path.is_file():
        raise OSError(f"{path.name} is not a usable worker file")
    return path.resolve(strict=True)


def select_backend(info, device, portable):
    """Override execution only on request. Keep the model and geometry intact."""
    if not portable:
        return info
    if device != "cpu":
        raise ValueError("the portable worker is CPU only")
    if info["engine"] == "llama":
        return info
    if info["engine"] != "magnitude" or info["architecture"] != "qwen35":
        raise ValueError("no validated portable path for this architecture")
    return dict(info,engine="llama",portable=True)


def check_tuning(engine, seconds):
    if seconds is not None:
        if engine != "magnitude":
            raise ValueError("startup tuning is only available on the Magnitude engine")
        if type(seconds) is not int or not 1 <= seconds <= 300:
            raise ValueError("choose a tuning budget between 1 and 300 seconds")


def launch(home, info, work, device, key_path, port, bin_dir=None, threads=None, batch_threads=None,
           tuning_seconds=None):
    engine = info["engine"]
    check_tuning(engine, tuning_seconds)
    model_path = Library(home).path(info["name"])
    if device not in ("cpu", "cuda", "metal") or not 1 <= port <= 65535:
        raise ValueError("invalid local worker options")
    if any(v is not None and (type(v) is not int or v < 1 or v > 256) for v in (threads, batch_threads)):
        raise ValueError("thread limits must be 1..256")
    # Do not inherit credentials, proxy settings, model repositories, tool
    # settings, dynamic-library overrides or telemetry exporters.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "HOME", "PATH", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "LANG",
        "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "CUDA_VISIBLE_DEVICES",
    }}
    cmd = [str(executable(engine, bin_dir)), "--host", "127.0.0.1", "--port", str(port),
           "--model", str(model_path)]
    if engine == "magnitude":
        if batch_threads is not None:
            raise ValueError("Magnitude uses one worker pool. Use --threads only.")
        env.update(REFLOW_WORKER_KEY=key_path.read_text("ascii").strip(),
                   REFLOW_CONVERSATIONS=str(work.concurrency))
        if tested_tool_profile(info,work,device):
            env["REFLOW_SINGLE_FUNCTION_GRAMMAR"] = "1"
        if threads:
            env["REFLOW_CPU_WORKERS"] = str(threads)
        cache = private_dir(home / "kernels")
        tag = f"{device}-{threads or 'auto'}"
        if tuning_seconds is not None:
            cmd += ["--tuning-budget", str(tuning_seconds)]
            tag += f"-tune-{tuning_seconds}"
        cache = private_dir(cache / tag)
        cmd.extend(["--no-projector", "--served-model", info["name"], "--device", device,
                    "--context-tokens", str(work.context), "--prefill-tokens", str(work.prefill),
                    "--method", "plain", "--kv-codec", "dense", "--cache-dir", str(cache)])
    else:
        cmd.extend(["--offline", "--no-webui", "--no-slots", "--api-key-file", str(key_path),
                    "--alias", info["name"], "--parallel", str(work.concurrency),
                    "--ctx-size", str(work.context * work.concurrency), "--cache-ram", "0",
                    "--no-context-shift",
                    "--batch-size", str(max(work.prefill, work.concurrency)),
                    "--ubatch-size", str(work.prefill), "--reasoning", "off"])
        if device == "cpu":
            cmd.extend(["--device", "none", "--gpu-layers", "0", "--no-kv-offload"])
        else:
            cmd.extend(["--device", "CUDA0" if device == "cuda" else "Metal",
                        "--gpu-layers", "all"])
        if threads:
            cmd.extend(["--threads", str(threads)])
        if batch_threads:
            cmd.extend(["--threads-batch", str(batch_threads)])
    return cmd, env


async def readiness(port, key, name):
    """Authenticate and check the served identity, never rely on a port opening."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(("GET /v1/models HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                      f"Authorization: Bearer {key}\r\nConnection: close\r\n\r\n").encode())
        await writer.drain()
        headers = await reader.readuntil(b"\r\n\r\n")
        if headers.split()[1] != b"200":
            return False
        body = await reader.read()
        if b"transfer-encoding: chunked" in headers.lower():
            from .server import decode_chunks
            body = decode_chunks(body)
        payload = json.loads(body)
        return any(x.get("id") == name for x in payload["data"])
    finally:
        writer.close()


@asynccontextmanager
async def worker(home, info, work, device, bin_dir=None, threads=None, batch_threads=None,
                 startup_timeout=600, stop=None, tuning_seconds=None):
    home = private_dir(home)
    # The operating system selects a loopback port. A stolen port must fail
    # authenticated readiness and must not receive the public client key.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        # Same protected key handling as the client, in a distinct, short-lived home.
        secret = token(Path(tmp))
        key_file = Path(tmp) / "server.key"
        cmd, env = launch(home, info, work, device, key_file, port, bin_dir, threads, batch_threads, tuning_seconds)
        started = time.monotonic()
        # Explicit local diagnostics for native startup failures. The default
        # discards worker output. Never send logs to another service.
        log = None
        if os.environ.get("REFLOW_DIAGNOSTICS") == "1":
            path = home / "startup-worker.log"
            try:
                regular(path)
            except FileNotFoundError:
                pass
            # Rotate privately, including when an earlier version used a wider mode.
            atomic_write(path, b"")
            log = path.open("ab")
        try:
            process = await asyncio.create_subprocess_exec(*cmd, env=env, cwd=tmp,
                                                          stdin=asyncio.subprocess.DEVNULL,
                                                          stdout=asyncio.subprocess.DEVNULL,
                                                          stderr=log or asyncio.subprocess.DEVNULL)
        finally:
            if log:
                log.close()
        try:
            while process.returncode is None:
                if stop is not None and stop.is_set():
                    raise InterruptedError("startup stopped")
                try:
                    ready = await asyncio.wait_for(readiness(port, secret, info["name"]), 2)
                except (OSError, EOFError, TimeoutError, ValueError, KeyError, IndexError):
                    ready = False
                if ready:
                    await asyncio.sleep(0.05)
                    if process.returncode is None:
                        yield process, port, secret, time.monotonic() - started
                        return
                if time.monotonic() - started > startup_timeout:
                    raise TimeoutError("model did not become ready before startup timeout")
                await asyncio.sleep(0.2)
            raise RuntimeError(f"local engine exited during startup ({process.returncode})")
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 10)
                except TimeoutError:
                    process.kill()
                    await process.wait()
