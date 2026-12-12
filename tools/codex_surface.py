"""Check a public, empty Codex test profile before inference.

Return an error without generating anything. Record only tool declarations
and input shapes, never the text, instructions, credentials or headers.
"""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import subprocess
import threading
import tempfile

from reflow import agent
from reflow.models import digest, private_dir, token
from tools.offline_codex import isolation


def surface(obj):
    def name(s):
        return s if isinstance(s, str) and re.fullmatch("[a-zA-Z0-9_.-]{1,64}", s) else "?"
    def tools(items, depth=0):
        if depth > 1 or not isinstance(items, list):
            return []
        return [[name(t.get("type")), name(t.get("name")), tools(t.get("tools"), depth+1)]
                for t in items[:64] if isinstance(t, dict)]
    return {"tool_groups": tools(obj.get("tools")), "input_types": [
        name(t.get("type")) for t in obj.get("input", []) if isinstance(t, dict)][:32],
        "keys": [name(n) for n in obj.keys()]}


def inspect(binary, name, home):
    if not isolation() or digest(binary) != binary.with_name("verified.sha256").read_text().strip():
        raise RuntimeError("requires the verified disconnected CLI")
    folder = private_dir(Path(tempfile.mkdtemp(dir=home, prefix="client-")))
    profile = private_dir(folder / "profile")
    workspace = private_dir(folder / "empty")
    service_key = token(profile)
    summary = []
    class First(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            expected = "Bearer " + service_key
            if (self.path == "/v1/responses"
                    and hmac.compare_digest(self.headers.get("Authorization", ""), expected)):
                length = int(self.headers.get("Content-Length", "0"))
                if 0 < length <= 4 << 20:
                    summary.append(surface(json.loads(self.rfile.read(length))))
            self.send_error(400, "End of transport probe")

    with HTTPServer(("127.0.0.1", 0), First) as server:
        server.timeout = 20
        port = server.server_address[1]
        agent.setup(profile, name, port)
        args, env = agent.command(profile, "List the files here.", binary, json_events=True)
        env.update(HOME=str(folder), USERPROFILE=str(folder), TMPDIR=str(private_dir(folder / "tmp")))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(args, cwd=workspace, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=40)
        finally:
            server.shutdown()
            thread.join()
            agent.undo(profile)
            (profile / "server.key").unlink()
    if not summary:
        raise RuntimeError("official CLI sent no authenticated Responses request")
    print("Local CLI request shape", json.dumps(summary[0]), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name")
    args = p.parse_args()
    inspect(Path("work/codex/codex").resolve(), args.name, Path("work/profile").resolve())
