"""Reversible Codex home. Never edit or read the user's global Codex profile."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from .models import SLUG, private_dir, regular, store_json, token


def configuration(name, port):
    if not SLUG.fullmatch(name) or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid local model or port")
    return f'''model = "{name}"
model_provider = "reflow"
check_for_update_on_startup = false
web_search = "disabled"
approval_policy = "never"
sandbox_mode = "read-only"

[analytics]
enabled = false

[feedback]
enabled = false

[otel]
exporter = "none"
trace_exporter = "none"
metrics_exporter = "none"

[model_providers.reflow]
name = "Reflow"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
env_key = "REFLOW_AGENT_TOKEN"
requires_openai_auth = false
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
'''.encode()


def verified(home):
    directory = private_dir(private_dir(home) / "codex")
    config = directory / "config.toml"
    receipt = directory / "reflow.json"
    for path in (config, receipt):
        if regular(path).st_size > 8192:
            raise ValueError("unexpected agent configuration size")
    data = json.loads(receipt.read_bytes())
    original = configuration(data["model"], data["port"])
    if config.read_bytes() != original or hashlib.sha256(original).hexdigest() != data["sha256"]:
        raise ValueError("configuration changed outside Reflow, preserving edits")
    return directory, data


def setup(home, model, port):
    payload = configuration(model, port)
    directory = private_dir(private_dir(home) / "codex")
    config = directory / "config.toml"
    receipt = directory / "reflow.json"
    if config.exists() or receipt.exists():
        _, data = verified(home)
        if data["model"] == model and data["port"] == port:
            return directory
        raise ValueError("remove the existing Reflow profile before switching targets")
    with config.open("xb") as f:
        f.write(payload)
    try:
        store_json(receipt, {"sha256": hashlib.sha256(payload).hexdigest(), "model": model, "port": port})
    except BaseException:
        if config.read_bytes() == payload:
            config.unlink()
        raise
    return directory


def undo(home):
    directory, _ = verified(home)
    (directory / "config.toml").unlink()
    (directory / "reflow.json").unlink()
    try:
        directory.rmdir()
    except OSError:
        pass  # Other files, including user-created data, belong to the user.


def command(home, task, executable=None, json_events=False):
    directory, data = verified(home)
    exe = executable or shutil.which("codex")
    if not exe:
        raise FileNotFoundError("Codex CLI is not installed")
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "HOME", "TMPDIR", "LANG", "TEMP", "TMP", "SYSTEMROOT", "WINDIR",
        "LOCALAPPDATA", "APPDATA", "USERPROFILE", "PATHEXT", "COMSPEC", "TERM"
    }}
    env.update(CODEX_HOME=str(directory.resolve()), REFLOW_AGENT_TOKEN=token(home),
               NO_PROXY="localhost,127.0.0.1,::1")
    args = [str(exe), "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
            "-m", data["model"], "-c", 'model_provider="reflow"',
            "-c", f'model_providers.reflow.base_url="http://127.0.0.1:{data["port"]}/v1"',
            "-c", 'model_providers.reflow.env_key="REFLOW_AGENT_TOKEN"',
            "-c", 'web_search="disabled"', "-c", "analytics.enabled=false",
            "-c", 'model_reasoning_effort="none"']
    # Keep the local provider within the available text and function API.
    # Apply these overrides at execution even for an earlier saved profile.
    for feature in ("image_generation", "apps", "tool_search", "multi_agent", "view_image",
                    "responses_websockets", "responses_websockets_v2", "goals",
                    "default_mode_request_user_input", "send_async_message", "send_message_to_user_async"):
        args.extend(("-c", f"features.{feature}=false"))
    if json_events:
        args.append("--json")
    return args + ["--", task], env


def execute(home, task):
    args, env = command(home, task)
    return subprocess.run(args, env=env, check=False).returncode
