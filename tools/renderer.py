"""Compare real vLLM HTTP preprocessing with both native adapters. No generation."""
from __future__ import annotations

import contextlib
import http.client
from importlib import metadata
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time

from reflow.client import strict_json
from reflow.models import digest
from reflow.protocols import require
from research import gpu_inputs
from research.measure import identity
from research.nvidia import gpu_trace, tokenizer_identity
from tools import check_encoding as native
from tools import encoding_control as control
from tools.live import free_port
from tools.offline_codex import isolation

# Files from the v0.31.0 commit in research/gpu_inputs.py.
FILES = {
    "vllm/entrypoints/launchers/render/entry.py": "02656cc6f330c15440f15c1585b2bb4574622f6e06c18d1b90dcc3a66dcca9fb",
    "vllm/entrypoints/launchers/render/app_state.py": "184f281bc8b09eb1335c603fe0340102163242b5d7a75bce0263f1731e542703",
    "vllm/renderers/online_renderer.py": "1ada26191425fd9d56c3525949f999826dad9f2c82df94ad586a1cf6f67b089e",
    "vllm/entrypoints/scale_out/render/serving.py": "51a0b1387cd2c64426bab99da625bf763ec9d8937d4905bb715b11a59e6177bd",
    "vllm/entrypoints/scale_out/render/api_router.py": "e36d6f102c52fa0332480211b772049dd0c2643ca8db75eb208dd14cc4fc9028",
    "vllm/entrypoints/launchers/api_server/entry.py": "4f60dee4693159b79016c6a84f016eb0ade024433807ff393ea782a31bb9f7e4",
    "vllm/renderers/hf.py": "ed79926358b7c6b6df08cc2c9dbee44b6508e5281ce860c750111d0864c3bb0d",
}
PARSER = {
    "vllm/sampling_params.py": "3c37c655a0a60851e3d96d946eb10d1cbb347dee6cd143f38a7fc18c6f66dd8b",
    "vllm/entrypoints/scale_out/token_in_token_out/protocol.py": "dc5bf12ea77222f6772874e4fbc7f3ebf27172d9502aca88ac38fe09744a2d21",
}
LOCK = Path(__file__).with_name("renderer-requirements.txt")
SOURCE = native.INPUTS / "tokenizer"
ENDPOINT = "/v1/chat/completions/render"
VARIANT = "78a5f69fecd5d59b0917fc5ff2995f149678ab99d45a5035ae988bcf5b06dcbb"


def verify():
    require(isolation() and os.geteuid() != 0, "use a loopback-only disposable network namespace")
    require(tokenizer_identity(SOURCE) == gpu_inputs.TOKENIZER_SHA, "different tokenizer")
    dist = metadata.distribution("vllm")
    require(dist.version == gpu_inputs.VLLM+"+cpu" and metadata.version("torch") == "2.13.0+cpu"
            and metadata.version("transformers") == "5.10.4"
            and metadata.version("tokenizers") == "0.22.2", "package mismatch")
    for path, sha in (FILES | PARSER).items():
        require(digest(Path(dist.locate_file(path))) == sha, f"vLLM source mismatch {path}")


def request(port, key, body=None):
    with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=30)) as client:
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        if body is None:
            client.request("GET", "/v1/models", headers=headers)
        else:
            client.request("POST", ENDPOINT, json.dumps(body).encode(), headers=headers)
        reply = client.getresponse()
        raw = reply.read(1 << 20)
        require(len(raw) < 1 << 20, "response too large")
        return reply.status, strict_json(raw)


def command(port, template):
    args = [sys.executable, "-m", "vllm.entrypoints.launchers.render.entry",
            "--host", "127.0.0.1", "--port", str(port),
            "--model", str(SOURCE), "--tokenizer", str(SOURCE), "--served-model-name", "fixed",
            "--language-model-only", "--enable-auto-tool-choice", "--tool-call-parser", "qwen3_coder",
            "--max-model-len", "4096", "--generation-config", "vllm", "--seed", "11"]
    if template is not None:
        args += ["--chat-template", str(template)]
    return args


def diagnostic(log, key):
    # Keep the worker log private. Only emit a bounded diagnostic on failure.
    for line in reversed(log.read_text(errors="replace").splitlines()):
        if re.search(r"\b\w*(Error|Exception): |unrecognized arguments:", line):
            msg = line.replace(key, "[redacted]")
            msg = re.sub(r"(?:https?://|/)[^ ]+", "[location]", msg)
            print("Renderer failed", re.sub(r"[^a-zA-Z0-9 .:_+-]", " ", msg)[:220], flush=True)
            break


@contextlib.contextmanager
def launch(folder, template):
    port = free_port()
    key = secrets.token_hex(32)
    env = {k: os.environ[k] for k in ("LANG", "PATH", "LD_LIBRARY_PATH") if k in os.environ}
    env.update(HOME=str(folder), VLLM_NO_USAGE_STATS="1", VLLM_API_KEY=key, VLLM_PLUGINS="",
               VLLM_HOST_IP="127.0.0.1", DO_NOT_TRACK="1", HF_HUB_DISABLE_TELEMETRY="1",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONNOUSERSITE="1",
               TOKENIZERS_PARALLELISM="false", OMP_NUM_THREADS="2")
    log = folder/"private.log"
    with log.open("xb") as out:
        process = subprocess.Popen(command(port, template), stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=out, env=env, start_new_session=True)
    try:
        until = time.monotonic() + 240
        while process.poll() is None and time.monotonic() < until:
            try:
                status, info = request(port, key)
            except ConnectionRefusedError:
                time.sleep(.2)
                continue
            require(status == 200 and [r["id"] for r in info["data"]] == ["fixed"], "model not ready")
            yield port, key
            return
        diagnostic(log, key)
        raise RuntimeError("renderer did not start")
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)


def parse(result):
    # Use the token-in API's receiving schema. A missing default in the
    # renderer wire format is only eligible after the actual parser reads it.
    from vllm.entrypoints.scale_out.token_in_token_out.protocol import GenerateRequest
    parsed = GenerateRequest.model_validate(result)
    require(parsed.token_ids == result["token_ids"], "receiver altered the token sequence")
    return parsed.sampling_params


def decoding_check(raw, parsed, body):
    keys = ("temperature", "seed", "top_p", "max_tokens")
    missing = [k for k in keys if k not in raw]
    effective = {k:getattr(parsed, k) for k in keys}
    def same(actual, wanted):
        return type(actual) in (int, float) and actual == wanted
    ok = (missing in ([], ["top_p"])
          and all(same(effective[k], body[k]) for k in keys)
          and all(same(raw[k], effective[k]) for k in keys if k in raw))
    return dict(omitted=missing, decoding=effective, decoding_match=ok)


def compare(variant, job, ref, status, result, *, parser=parse):
    body = job["body"]
    require(variant in ("original", "instruction") and identity(body) == ref["body"]
            and job["id"] == ref["index"] and job["mode"] == ref["mode"], "unmatched input")
    row = dict(variant=variant, index=ref["index"], mode=job["mode"], body=ref["body"], status=status)
    if status != 200:
        return dict(row, match=False, received=identity(result))
    ids = result["token_ids"]
    require(isinstance(ids, list) and 0 < len(ids) <= 4096 and
            all(type(n) is int and 0 <= n < 2**31 for n in ids), "invalid renderer tokens")
    require(result.get("model") == "fixed" and result.get("stream") is True, "changed request")
    params = dict(result["sampling_params"])
    decoding = decoding_check(params, parser(result), body)
    encoded = identity(ids)
    return dict(row, count=len(ids), ids=encoded, **decoding,
                publisher=encoded == ref["reference_ids"], match=encoded == ref["native_ids"])


def emit(row):
    print("RENDER", json.dumps(row, sort_keys=True, allow_nan=False), flush=True)


def measure():
    verify()
    native_rows = control.controls()
    jobs = gpu_trace(native.SEED, 4)
    header = dict(revision=os.environ["REFLOW_REVISION"], core=gpu_inputs.CORE,
                  sources=identity(FILES), parser=identity(PARSER), wheels=digest(LOCK), tokenizer=gpu_inputs.TOKENIZER_SHA,
                  instruction=VARIANT, reference=control.RECORD_SHA, endpoint=ENDPOINT,
                  cpu_renderer=metadata.version("vllm"), gpu_measured=False, inference=False)
    emit(header)
    passed = True
    for label in ("original", "instruction"):
        with tempfile.TemporaryDirectory(dir=native.HOME) as d:
            folder = Path(d)
            template = None
            if label == "instruction":
                template = folder/"matched.jinja"
                original = (SOURCE/"chat_template.jinja").read_text(encoding="utf-8")
                template.write_bytes(control.trial_template(original).encode("utf-8"))
                require(digest(template) == VARIANT, "unverified template")
            with launch(folder, template) as (port, key):
                for job, ref in zip(jobs, native_rows, strict=True):
                    row = compare(label, job, ref, *request(port, key, job["body"]))
                    emit(row)
                    passed &= row.get("decoding_match", False)
                    if label == "instruction":
                        passed &= row["match"]
                    else:
                        passed &= row.get("publisher", False)
                # Non-default settings must survive the exact same endpoint.
                # They are a separate transport control, never an inference arm.
                probe = dict(jobs[0]["body"], temperature=.5, top_p=.875)
                status, result = request(port, key, probe)
                require(status == 200 and identity(result["token_ids"]) == native_rows[0]["native_ids"],
                        "missing nondefault control")
                fields = decoding_check(dict(result["sampling_params"]), parse(result), probe)
                emit(dict(nondefault=label, body=identity(probe), ids=identity(result["token_ids"]), **fields))
                passed &= fields["decoding_match"] and not fields["omitted"]
    verify()
    emit(dict(verified_end=True, passed=passed))
    require(passed, "unmatched vLLM renderer results")


if __name__ == "__main__":
    measure()
