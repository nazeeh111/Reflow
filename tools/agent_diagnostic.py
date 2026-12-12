"""Observe types and failure classes in isolated synthetic Codex traffic only.

No input or answer text, arguments, credentials, paths or tool output leave
this process. The real gateway, backend, model and CLI are unmodified.
"""
import json
import os

from reflow import cli, server
from tools.offline_codex import isolation


def classify(body):
    facts = []
    if not isinstance(body.get("input"), list):
        return facts
    for item in body["input"]:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "function_call":
            name = item.get("name")
            try:
                args = json.loads(item.get("arguments", "{}"))
            except (TypeError, ValueError):
                args = {}
            command = args.get("cmd") if isinstance(args, dict) else None
            facts.append({"call": name if name in ("exec_command", "write_stdin") else "other",
                          "cmd": isinstance(command, str),
                          "explicit_permissions": isinstance(args, dict) and bool(args.get("sandbox_permissions")),
                          "escalation_request": isinstance(args, dict) and args.get("sandbox_permissions") == "require_escalated",
                          "workdir": isinstance(args, dict) and bool(args.get("workdir")),
                          "plain_read": command == "cat counts.txt",
                          "read": isinstance(command, str) and "counts.txt" in command})
        if item.get("type") in ("function_call_output", "custom_tool_call_output"):
            value = str(item.get("output", "")).lower()
            classes = ("not permitted", "permission denied", "denied", "not allowed", "execvp",
                       "bwrap", "bubblewrap", "landlock", "sandbox", "namespace", "not found", "no such file",
                       "required", "install", "unavailable", "not installed", "could not", "no usable",
                       "support", "disabled", "couldn't", "run as", "no permissions", "not supported",
                       "timed out", "blocked", "invalid", "unknown", "failed", "error",
                       "missing field", "arguments", "unsupported", "unrecognized",
                       "exit code 0", "exit code 1", "ticket=", "red=", "blue=")
            flags = [x for x in classes if x in value]
            flags.extend(x for x in ("approval", "policy", "escalat", "never", "forbidden", "requires",
                                      "rejected", "reject", "argument", "configuration", "timed", "start",
                                      "command", "exec_command", "option", "os error", "createprocess",
                                      "userns", "limit", "unexpected", "unsupported", "filesystem",
                                      "environment", "safe", "check", "codex-linux", "prohibited",
                                      "capability", "execution", "executable", "no permissions",
                                      "can't", "cannot", "validation", "input", "schema", "match", "exceed",
                                      "exit status", "available", "user", "tool", "task", "binary") if x in value)
            facts.append({"result_flags": flags})
    return facts


def main():
    if os.environ.get("REFLOW_PUBLIC_TEST") != "1" or not isolation():
        raise RuntimeError("synthetic isolated CI only")
    validate = server.validate
    def observe(raw, model, **kwargs):
        result = validate(raw, model, **kwargs)
        if kwargs.get("responses"):
            facts = classify(result)
            if facts:
                print("CLIENT_EVENTS", json.dumps(facts[-4:]), flush=True)
        return result
    server.validate = observe
    try:
        return cli.main()
    finally:
        server.validate = validate


if __name__ == "__main__":
    raise SystemExit(main())
