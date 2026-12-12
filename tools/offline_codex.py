"""Run inside a disconnected host with loopback available. No model downloads."""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from reflow import agent
from reflow.client import status_at
from reflow.models import Library, digest, private_dir, token


def isolation():
    """Recognize a Linux namespace with no external interfaces or routes."""
    if sys.platform != "linux":
        return False
    # unshare --net keeps the outer mount namespace. sysfs may still list
    # the host's interfaces. Ask the kernel from the current net namespace.
    names = {name for _, name in socket.if_nameindex()}
    routes = Path("/proc/net/route").read_text().splitlines()[1:]
    ipv6 = Path("/proc/net/ipv6_route")
    routes6 = ipv6.read_text().splitlines() if ipv6.exists() else []
    return (names == {"lo"} and all(x.split()[0] == "lo" for x in routes if x.strip())
            and all(x.split()[-1] == "lo" for x in routes6 if x.strip()))


def file_evidence(outputs, nonce, number, ticket_only):
    """The lookup can legitimately read only the first line. Arithmetic needs both."""
    # A tool may read individual lines in separate shell invocations. Keep
    # the fields in the same task, never pool evidence between tasks.
    ticket = any(re.search(r"(?<![a-z0-9])" + re.escape(nonce) + r"(?![a-z0-9])", x) for x in outputs)
    red = any(re.search(r"(?<![0-9])" + str(number) + r"(?![0-9])", x) for x in outputs)
    return ticket and (ticket_only or red)


def sum_after_read(outputs, nonce, number):
    """Did a later successful command return just the expected decimal sum?

    Do not infer a particular calculation or retain command text. Exclude an
    echoed number in the input read itself or a substring of another number.
    """
    for i, output in enumerate(outputs):
        if output.strip() == str(number + 5) and file_evidence(outputs[:i], nonce, number, False):
            return True
    return False


def prompt(ticket_only=False, guided=False):
    if ticket_only:
        return ("Read counts.txt in this folder with a local tool. Return only the value "
                "following ticket= on the first line. No surrounding text or formatting.")
    if guided:
        return ("Use exec_command with cmd set to cat counts.txt in the current directory. "
                "Wait for its output. Reply with the exact ticket, then /, then red plus blue "
                "as one decimal integer. No other text.")
    return ("Read counts.txt in the working folder using a local read-only tool. "
            "Return just the ticket value, a slash, and the sum of red and blue. No other text.")


def exercise(home, name, port, binary, root, timeout=240, *, trusted_sha256, guided=False, ticket_only=False,
             fixed_case=None, client_home=None):
    binary = Path(binary).resolve(strict=True)
    if digest(binary) != trusted_sha256:
        raise ValueError("Codex CLI differs from the trusted artifact")
    info = Library(home).load(name)
    isolated = isolation()
    if not isolated:
        raise ValueError("this test requires an externally isolated Linux namespace with only loopback")
    key = token(home if client_home is None else client_home)
    before = status_at(port, key)
    if (before.get("model") != name or before.get("sha256") != info["sha256"]
            or not before.get("worker_sha256") or not before.get("session")):
        raise ValueError("model identity verification failed")
    # The answer depends on a random file and is never included in the prompt.
    case = private_dir(Path(tempfile.mkdtemp(prefix="case-", dir=root)))
    profile = private_dir(case / "profile")
    if fixed_case is None:
        directory = private_dir(case / "task")
        number = secrets.randbelow(9000) + 1000
        nonce = secrets.token_hex(6)
    else:
        directory, nonce, number = fixed_case
        if not re.fullmatch(r"[0-9a-f]{12}", nonce) or type(number) is not int or not 1000 <= number < 10000:
            raise ValueError("invalid synthetic file")
    secret = f"{nonce}/{number+5}"
    data = f"ticket={nonce}\nred={number}\nblue=5\n"
    if fixed_case is None:
        (directory / "counts.txt").write_text(data)
    elif (directory / "counts.txt").read_text() != data:
        raise ValueError("paired input changed")
    agent.setup(profile, name, port)
    # Only the ephemeral profile sees this local client key. Do not copy an
    # existing Codex home, provider account or global user settings.
    with os.fdopen(os.open(profile / "server.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(key + "\n")
    question = prompt(ticket_only, guided)
    if ticket_only:
        secret = nonce
    command, env = agent.command(profile, question, binary, json_events=True)
    env["HOME"] = str(case)
    env["USERPROFILE"] = str(case)
    env["TMPDIR"] = str(private_dir(case / "temp"))
    start = time.monotonic()
    transcript, status = "", "unknown"
    diagnostics = []
    try:
        result = subprocess.run(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=timeout)
        transcript = result.stdout
        status = result.returncode
        if result.returncode:
            # Avoid recording user data, credentials, full logs or absolute paths.
            lines = (result.stderr + result.stdout).lower()
            if os.environ.get("REFLOW_PUBLIC_TEST") == "1":
                # Only the synthetic test in the empty CI namespace opts in.
                # Never publish outputs of tool executions or model text.
                errors = result.stderr.splitlines()
                for raw in result.stdout.splitlines():
                    try:
                        event = json.loads(raw)
                    except ValueError:
                        continue
                    if event.get("type") in ("error", "turn.failed"):
                        errors.append(str(event.get("message") or event.get("error", {}).get("message", "")))
                for line in errors[-5:]:
                    line = line.replace(env["REFLOW_AGENT_TOKEN"], "[redacted]")
                    line = re.sub(r"(?i)(?:https?://|/|[a-z]:\\)\S+|[\w-]{24,}", "[redacted]", line)
                    diagnostics.append(line[:280])
            if "operation not permitted" in lines or "permission denied" in lines:
                status = "permission denied"
            elif "connection refused" in lines or "error sending request" in lines:
                status = "local connection failed"
            elif "configuration" in lines or "config.toml" in lines:
                status = "configuration error"
    except subprocess.TimeoutExpired:
        status = "timeout"
    finally:
        agent.undo(profile)
        # Remove only generated test input and the temporary copy of the key.
        (profile / "server.key").unlink(missing_ok=True)
    if diagnostics:
        print("Disconnected CLI diagnostic", json.dumps(diagnostics), file=sys.stderr)
    final, commands, attempts, items = "", [], [], []
    for line in transcript.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("type") != "item.completed":
            continue
        item = obj.get("item", {})
        kind = item.get("type", "")
        if re.fullmatch("[a-z_]{1,45}", kind):
            items.append(kind)
        if kind == "error" and os.environ.get("REFLOW_PUBLIC_TEST") == "1":
            detail = str(item.get("message") or "").replace(env["REFLOW_AGENT_TOKEN"], "[redacted]")
            detail = re.sub(r"(?i)(?:https?://|/|[a-z]:\\)\S+|[\w-]{24,}", "[redacted]", detail)
            print("Disconnected CLI tool diagnostic", json.dumps(detail[:360]), file=sys.stderr)
        if kind == "agent_message":
            final = item.get("text", "")
        if kind == "command_execution":
            output = item.get("aggregated_output") or ""
            label = next((s for s in ("operation not permitted", "permission denied", "not found",
                                      "bubblewrap", "bwrap", "sandbox", "no such file", "blocked",
                                      "not allowed", "failed") if s in output.lower()), None)
            attempts.append({"exit": item.get("exit_code"), "read_requested": "counts.txt" in
                             (item.get("command") or ""), "failure_class": label})
            if item.get("exit_code") == 0:
                commands.append(output)
                attempts[-1]["returned_ticket"] = file_evidence([output], nonce, number, True)
                attempts[-1]["returned_red"] = bool(re.search(
                    r"(?<![0-9])" + str(number) + r"(?![0-9])", output))
    file_observed = file_evidence(commands, nonce, number, ticket_only)
    unchanged = (directory / "counts.txt").read_text() == data
    after = status_at(port, key)
    same = all(after.get(k) == before[k] for k in ("sha256", "worker_sha256", "session", "model"))
    responses = {k: after["counters"][k] - before["counters"][k]
                 for k in ("responses_started", "responses_completed")}
    served = responses["responses_started"] >= responses["responses_completed"] >= 2
    read_requested = any(a["exit"] == 0 and a["read_requested"] for a in attempts)
    correct = (final.strip() == secret and file_observed and read_requested and unchanged and status == 0
               and same and served and isolation() and digest(binary) == trusted_sha256)
    return {"model": name, "task": "ticket" if ticket_only else "ticket-and-sum", "guided_command": guided, "input_sha256": hashlib.sha256(data.encode()).hexdigest(),
            "weights_sha256": before["sha256"], "worker_sha256": before["worker_sha256"],
            "codex_sha256": digest(Path(binary).resolve()), "worker_unchanged": same,
            "network": "Linux loopback only", "tool_executions": len(commands), **responses,
            "command_attempts": attempts, "completed_items": items, "ticket_returned": nonce in final,
            "exit": status, "elapsed_seconds": time.monotonic()-start, "file_observed": file_observed,
            "later_sum_observed": None if ticket_only else sum_after_read(commands, nonce, number),
            "evidence_version": 3, "file_unchanged": unchanged, "answer_correct": final.strip() == secret,
            "expected_sha256": hashlib.sha256(secret.encode()).hexdigest(),
            "actual_sha256": hashlib.sha256(final.strip().encode()).hexdigest(), "correct": correct}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--binary", default=shutil.which("codex"))
    p.add_argument("--sha256", required=True, help="digest of the verified Codex executable")
    p.add_argument("--port", type=int, default=9527)
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("model")
    args = p.parse_args()
    if not args.binary:
        p.error("a local Codex CLI is required")
    result = exercise(args.home.resolve(), args.model, args.port, args.binary,
                      private_dir(args.work.resolve()), args.timeout, trusted_sha256=args.sha256)
    print(json.dumps(result))
    return 0 if result["correct"] else 1


if __name__ == "__main__":
    sys.exit(main())
