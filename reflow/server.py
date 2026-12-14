"""One bounded, authenticated ingress to a private local inference worker."""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import re
import ssl
import time
from dataclasses import dataclass
from http import HTTPStatus

from .models import HEX
from .guidance import repeat_turn
from .events import Completion

MAX_BODY = 4 << 20
MAX_HEADER = 32768
LIMIT_SECONDS = 900
POST = {"/v1/chat/completions", "/v1/responses", "/v1/messages", "/v1/messages/count_tokens",
        "/anthropic/v1/messages", "/anthropic/v1/messages/count_tokens"}
GET = {"/v1/models", "/health", "/reflow/status"}


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def endpoint(host, port, cert=None, key=None):
    address = ipaddress.ip_address(host)
    if not 0 <= port <= 65535 or bool(cert) != bool(key):
        raise ValueError("invalid endpoint or incomplete TLS configuration")
    if not address.is_loopback and not cert:
        raise ValueError("remote listeners require --cert and --tls-key")
    if cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        return ctx
    return None


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def _invalid(value):
    raise ValueError("invalid constant")


def local_functions(declarations):
    """Flatten only the default client namespace, preserving names and order."""
    flat = []
    for item in declarations:
        if isinstance(item, dict) and item.get("type") == "namespace":
            members = item.get("tools")
            # Codex exec offers this interactive helper even in read-only,
            # noninteractive mode. It cannot be called by a headless agent.
            if (item.get("name") == "message_user" and len(declarations) > 1
                    and isinstance(members, list) and len(members) == 1
                    and isinstance(members[0], dict) and members[0].get("type") == "function"
                    and members[0].get("name") == "request_user_input"
                    and any(isinstance(x, dict) and x.get("type") == "function"
                            and x.get("name") == "exec_command" for x in declarations)):
                continue
            if item.get("name") != "functions" or not isinstance(members, list) or not members:
                raise Problem(400, "only the default functions namespace is supported")
            flat.extend(members)
        else:
            flat.append(item)
    names = set()
    for item in flat:
        if not isinstance(item, dict) or item.get("type") not in ("function", "custom"):
            raise Problem(400, "only client function declarations may be grouped")
        name = item.get("name")
        if not isinstance(name, str) or not name or name in names:
            raise Problem(400, "missing or ambiguous client function name")
        names.add(name)
    return flat


def validate(body, model, *, responses=False):
    """Only data and client-side function tools. No worker control or media fetches."""
    try:
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=_object, parse_constant=_invalid)
        if not isinstance(obj, dict) or obj.get("model") != model:
            raise Problem(400, "select the loaded local model")
        if type(obj.get("stream", False)) is not bool:
            raise ValueError()
        if any(obj.get(k, False) is not False for k in ("background", "store")):
            raise Problem(400, "background work and server storage are disabled")
        if "previous_response_id" in obj and obj["previous_response_id"] is not None:
            raise Problem(400, "send the full conversation for stateless inference")
        declarations = obj.get("tools", [])
        if not isinstance(declarations, list):
            raise Problem(400, "tools must be an array")
        if responses and any(isinstance(t, dict) and t.get("type") == "namespace" for t in declarations):
            declarations = obj["tools"] = local_functions(declarations)
        for declaration in declarations:
            kind = declaration.get("type", "function") if isinstance(declaration, dict) else None
            if kind not in ("function", "custom"):
                # Never echo a user-supplied description, name or arbitrary type.
                label = kind if kind in ("web_search", "image_generation", "namespace", "tool_search",
                                         "computer", "local_shell", "shell", "mcp") else "unknown"
                raise Problem(400, f"unsupported local tool type ({label})")
        banned = {"trust_remote_code", "auto_map", "remote_code", "model_path", "chat_template",
                  "image_url", "input_audio", "file_url", "video_url", "mcp_servers",
                  "adapter", "lora", "mmproj", "tools_runtime", "file_id", "model_url", "extra_params"}
        def visit(node, depth, schema=False):
            if depth > 64:
                raise ValueError()
            if isinstance(node, dict):
                if not schema and (banned.intersection(node) or node.get("type") in (
                        "image", "input_image", "input_file", "file", "input_audio", "audio", "video")):
                    raise Problem(400, "only text, schemas and client-side tools are accepted")
                for field, item in node.items():
                    # Schema property names are declarative. Limit this exception
                    # to a recognized schema container, not arbitrary user content.
                    child = schema or (field in ("parameters", "input_schema") and
                                       isinstance(node.get("name"), str)) or (
                                       field == "schema" and (node.get("type") == "json_schema"
                                       or isinstance(node.get("name"), str)))
                    visit(item, depth + 1, child)
            elif isinstance(node, list):
                for item in node:
                    visit(item, depth + 1, schema)
        visit(obj, 0)
    except (ValueError, TypeError, RecursionError) as e:
        raise Problem(400, "invalid JSON request") from e
    return obj


def route(path, engine):
    if path.startswith("/anthropic/"):
        path = path[len("/anthropic"):]
    if engine == "magnitude" and path.startswith("/v1/messages"):
        return "/anthropic" + path
    return path


def decode_chunks(body):
    chunks = bytearray()
    while True:
        line, sep, body = body.partition(b"\r\n")
        n = int(line.split(b";")[0], 16)
        if not sep or n < 0 or body[n:n + 2] != b"\r\n":
            raise ValueError("truncated chunk")
        if not n:
            return bytes(chunks)
        chunks.extend(body[:n])
        body = body[n + 2:]


def headers(raw):
    if len(raw) > MAX_HEADER:
        raise Problem(431, "headers too large")
    top, *lines = raw[:-4].split(b"\r\n")
    fields = {}
    for line in lines:
        name, sep, value = line.partition(b":")
        name = name.lower()
        if not sep or not re.fullmatch(b"[a-z0-9-]+", name) or name in fields:
            raise Problem(400, "invalid or duplicate header")
        fields[name] = value.strip()
    return top, fields


async def error(writer, status, reason):
    body = json.dumps({"error": {"message": reason, "type": "reflow_error"}}).encode()
    writer.write((f"HTTP/1.1 {status} {HTTPStatus(status).phrase}\r\nContent-Type: application/json\r\n"
                  f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body)
    await writer.drain()


@dataclass
class Counters:
    active: int = 0
    queued: int = 0
    rejected: int = 0
    cancelled: int = 0
    responses_started: int = 0
    responses_completed: int = 0


class DeadlineGate:
    """Nonpreemptive earliest deadline first with stable FIFO ties."""

    def __init__(self, permits):
        self.free = permits
        self.waiting = {}

    async def acquire(self, target):
        if self.free:
            self.free -= 1
            return
        ticket = asyncio.get_running_loop().create_future()
        self.waiting[ticket] = target
        try:
            await ticket
        except asyncio.CancelledError:
            if ticket in self.waiting:
                del self.waiting[ticket]
            elif not ticket.cancelled():
                self.release()  # cancelled after the grant, before the coroutine ran
            raise

    def release(self):
        while self.waiting:
            first = min(self.waiting, key=self.waiting.get)
            del self.waiting[first]
            if not first.done():
                first.set_result(None)
                return
        self.free += 1


class Gateway:
    def __init__(self, model, engine, key, worker_key, port, concurrency, queue=8, connect=None,
                 identity=None, queue_order="fifo"):
        if not HEX.fullmatch(key) or not HEX.fullmatch(worker_key) or key == worker_key:
            raise ValueError("distinct 256-bit client and worker keys required")
        if not 1 <= concurrency <= 32 or not 0 <= queue <= 1024:
            raise ValueError("invalid admission budget")
        self.model, self.engine, self.key = model, engine, key.encode()
        self.worker_key, self.port = worker_key, port
        self.counters = Counters()
        if queue_order not in ("fifo", "deadline"):
            raise ValueError("unsupported queue order")
        self.queue_order = queue_order
        self.gate = DeadlineGate(concurrency) if queue_order == "deadline" else asyncio.Semaphore(concurrency)
        self.limit = concurrency + queue
        self.connect = connect or asyncio.open_connection
        self.connections = 0
        self.identity = identity or {}

    async def request(self, reader):
        line, fields = headers(await reader.readuntil(b"\r\n\r\n"))
        parts = line.split()
        if len(parts) != 3 or parts[2] not in (b"HTTP/1.1", b"HTTP/1.0"):
            raise Problem(400, "invalid HTTP")
        method, path = parts[0].decode("ascii"), parts[1].decode("ascii")
        auth = fields.get(b"authorization", b"")
        secret = auth[7:] if auth.startswith(b"Bearer ") else b""
        if b"x-api-key" in fields:
            if auth:
                raise Problem(401, "use one credential")
            secret = fields[b"x-api-key"]
        if not hmac.compare_digest(secret, self.key):
            raise Problem(401, "authentication required")
        if b"origin" in fields or b"upgrade" in fields:
            raise Problem(403, "browser origins and protocol upgrades disabled")
        if not (method == "POST" and path in POST or method == "GET" and path in GET):
            raise Problem(404, "unknown endpoint")
        if b"transfer-encoding" in fields or b"content-encoding" in fields:
            raise Problem(400, "send an uncompressed body with Content-Length")
        length = fields.get(b"content-length", b"0")
        if not length.isdigit() or len(length) > 9 or int(length) > MAX_BODY:
            raise Problem(413, "request too large")
        body = await reader.readexactly(int(length))
        if method == "POST":
            if fields.get(b"content-type", b"").split(b";")[0].lower() != b"application/json":
                raise Problem(415, "expected application/json")
            obj = validate(body, self.model, responses=path == "/v1/responses")
            guided = None
            if (self.engine == "magnitude" and self.identity.get("repeat_hint") is True
                    and len(body) <= 1024 and b"x-reflow-tool-hint" not in fields):
                guided = repeat_turn(path, obj, variant=self.identity.get("tool_hint", "repeat"))
                # A Responses namespace can normalize to one declaration. Only
                # guide an original, standalone function as in the measured pairs.
                if guided and path == "/v1/responses" and json.loads(body)["tools"] != obj["tools"]:
                    guided = None
            if guided is not None or (path == "/v1/responses" and "tools" in obj):
                body = json.dumps(guided or obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
                if len(body) > MAX_BODY:
                    raise Problem(413, "request too large")
        elif body:
            raise Problem(400, "GET has no body")
        millis = fields.get(b"x-reflow-timeout-ms", b"900000")
        if not millis.isdigit() or len(millis) > 6 or not 1 <= int(millis) <= LIMIT_SECONDS * 1000:
            raise Problem(400, "invalid timeout")
        progress = self.engine == "magnitude" and fields.get(b"magnitude-include-progress") == b"true"
        target = fields.get(b"x-reflow-target-ms", millis)
        if not target.isdigit() or len(target) > 6 or not 1 <= int(target) <= LIMIT_SECONDS * 1000:
            raise Problem(400, "invalid latency target")
        return method, route(path, self.engine), body, int(millis)/1000, progress, min(int(millis), int(target))/1000

    async def handle(self, reader, writer):
        start = time.monotonic()
        sent = [False, False]  # HTTP headers, then an observed terminal SSE frame
        self.connections += 1
        try:
            if self.connections > self.limit + 32:
                raise Problem(503, "connection limit")
            async with asyncio.timeout(15):
                method, path, body, timeout, progress, target = await self.request(reader)
            if path == "/reflow/status":
                data = json.dumps({**self.identity, "counters": vars(self.counters)}).encode()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nCache-Control: no-store\r\n"
                             + f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
                await writer.drain()
                return
            deadline = start + timeout
            async with asyncio.timeout(max(0, deadline - time.monotonic())):
                task = asyncio.create_task(self.forward(writer, method, path, body, start, sent, progress, start+target))
                gone = asyncio.create_task(reader.read(1))
                try:
                    done, _ = await asyncio.wait([task, gone], return_when=asyncio.FIRST_COMPLETED)
                    if task in done:
                        await task
                    elif not sent[1]:
                        self.counters.cancelled += 1
                finally:
                    for item in (task, gone):
                        item.cancel()
                    await asyncio.gather(task, gone, return_exceptions=True)
        except Problem as exc:
            if not sent[0]:
                await error(writer, exc.status, exc.message)
        except TimeoutError:
            if not sent[0]:
                await error(writer, 504, "deadline exceeded")
        except (asyncio.LimitOverrunError, UnicodeError):
            if not sent[0]:
                await error(writer, 400, "invalid headers")
        except (OSError, EOFError, ValueError, IndexError):
            if not sent[0] and not writer.is_closing():
                try:
                    await error(writer, 502, "stream unavailable")
                except OSError:
                    pass
        finally:
            self.connections -= 1
            writer.close()

    async def forward(self, writer, method, path, body, start, sent, progress, deadline):
        gated = method == "POST"
        if gated:
            if self.counters.queued + self.counters.active >= self.limit:
                self.counters.rejected += 1
                raise Problem(429, "queue full")
            self.counters.queued += 1
            try:
                if self.queue_order == "deadline":
                    await self.gate.acquire(deadline)
                else:
                    await self.gate.acquire()
            finally:
                self.counters.queued -= 1
            self.counters.active += 1
        upstream = None
        try:
            queue_ms = (time.monotonic() - start) * 1000
            reader, upstream = await self.connect("127.0.0.1", self.port)
            if path == "/v1/responses":
                self.counters.responses_started += 1
            detail = "Magnitude-Include-Progress: true\r\n" if progress else ""
            upstream.write((f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                            f"{detail}"
                            f"Authorization: Bearer {self.worker_key}\r\n"
                            "Anthropic-Version: 2023-06-01\r\nContent-Type: application/json\r\n"
                            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body)
            await upstream.drain()
            line, fields = headers(await reader.readuntil(b"\r\n\r\n"))
            code = int(line.split()[1])
            mime = fields.get(b"content-type", b"application/json").split(b";")[0].lower()
            if mime not in (b"application/json", b"text/event-stream", b"text/plain"):
                raise Problem(502, "unexpected worker content")
            status = HTTPStatus(code)
            length = fields.get(b"content-length")
            if length is not None and not length.isdigit():
                raise Problem(502, "invalid worker length")
            chunks = fields.get(b"transfer-encoding", b"").lower() == b"chunked"
            if chunks and length is not None:
                raise Problem(502, "ambiguous worker response")
            framing = ("Transfer-Encoding: chunked\r\n" if chunks else
                       f"Content-Length: {int(length)}\r\n" if length is not None else "")
            writer.write((f"HTTP/1.1 {code} {status.phrase}\r\nContent-Type: {mime.decode()}\r\n"
                          f"{framing}X-Reflow-Queue-Ms: {queue_ms:.3f}\r\n"
                          "Cache-Control: no-store\r\nConnection: close\r\n\r\n").encode())
            sent[0] = True
            await writer.drain()
            protocol = {"/v1/chat/completions":"chat", "/v1/responses":"responses",
                        "/v1/messages":"messages", "/anthropic/v1/messages":"messages"}.get(path)
            receipt = (Completion(chunks, protocol) if protocol and code == 200
                       and mime == b"text/event-stream" else None)
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
                if receipt and receipt.feed(data):
                    sent[1] = True
                    if protocol == "responses":
                        self.counters.responses_completed += 1
        finally:
            if upstream:
                upstream.close()
            if gated:
                self.counters.active -= 1
                self.gate.release()


async def serve(gateway, process, host, port, tls, stop, ready):
    server = await asyncio.start_server(gateway.handle, host, port, ssl=tls, limit=MAX_HEADER)
    async with server:
        ready(server.sockets[0].getsockname()[1])
        while not stop.is_set():
            if process.returncode is not None:
                raise RuntimeError("local engine exited unexpectedly")
            await asyncio.sleep(0.15)
