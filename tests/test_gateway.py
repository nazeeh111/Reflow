import asyncio
import io
import json
import socket
import unittest

from reflow.client import sse
from reflow.server import Gateway, Problem, decode_chunks, endpoint, route, validate
from research.protocols import PATHS, decode, payload

CLIENT, WORKER = "1"*64, "2"*64


def stream_fixture(proto, tools):
    """Synthetic wire inputs. They cannot establish model capability."""
    events = []
    if proto == "chat":
        def frame(delta, reason=None):
            events.append({"choices": [{"delta": delta, "finish_reason": reason, "index": 0}]})
        frame({"role": "assistant"})
        if tools:
            for i, value in enumerate((4, 7)):
                frame({"tool_calls": [{"index": i, "id": str(i),
                                       "function": {"name": "lookup", "arguments": '{"n":'}}]})
                frame({"tool_calls": [{"index": i, "function": {"arguments": str(value)+"}"}}]})
        else:
            frame({"content": '{"n":'})
            frame({"content": "7}"})
        frame({}, "tool_calls" if tools else "stop")
        events.append("[DONE]")
    elif proto == "responses":
        events.append({"type": "response.created", "response": {"id": "resp_fixture"}})
        final = []
        for i, value in enumerate((4, 7) if tools else (7,)):
            item = {"id": "m"+str(i), "type": "function_call" if tools else "message"}
            data = {"item_id": item["id"], "output_index": i}
            if tools:
                item.update(call_id="call"+str(i), name="lookup", arguments="")
            events.append({"type": "response.output_item.added", "output_index": i, "item": item.copy()})
            for piece in ('{"n":', str(value)+"}"):
                events.append({"type": "response.function_call_arguments.delta" if tools
                               else "response.output_text.delta", **data, "delta": piece})
            result = '{"n":' + str(value) + "}"
            if tools:
                events.append({"type": "response.function_call_arguments.done", **data, "arguments": result})
                item.update(arguments=result)
            else:
                item.update(content=[{"type": "output_text", "text": result}])
            events.append({"type": "response.output_item.done", "output_index": i, "item": item})
            final.append(item)
        events.append({"type": "response.completed", "response": {"id": "resp_fixture", "status": "completed", "output": final}})
    else:
        events.append({"type": "message_start"})
        for i, value in enumerate((4, 7) if tools else (7,)):
            block = {"type": "tool_use", "id": str(i), "name": "lookup"} if tools else {"type": "text"}
            events.append({"type": "content_block_start", "index": i, "content_block": block})
            for piece in ('{"n":', str(value)+"}"):
                delta = {"type": "input_json_delta", "partial_json": piece} if tools else {
                    "type": "text_delta", "text": piece}
                events.append({"type": "content_block_delta", "index": i, "delta": delta})
            events.append({"type": "content_block_stop", "index": i})
        events.append({"type": "message_delta", "delta": {"stop_reason": "tool_use" if tools else "end_turn"}})
        events.append({"type": "message_stop"})
    return events


def encode(event):
    return ("data: " + (json.dumps(event) if isinstance(event, dict) else event) + "\n\n").encode()


async def pair():
    left, right = socket.socketpair()
    return await asyncio.gather(asyncio.open_connection(sock=left), asyncio.open_connection(sock=right))


class Transport(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tasks, self.writers, self.requests = [], [], []
        self.first, self.disconnected = asyncio.Event(), asyncio.Event()
        self.gateway = Gateway("local", "magnitude", CLIENT, WORKER, 9528, 1, 1, self.worker)

    async def asyncTearDown(self):
        for w in self.writers:
            w.close()
        for task in self.tasks:
            if not task.done():
                task.cancel()
        results = await asyncio.gather(*self.tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise result
        for w in self.writers:
            try:
                await w.wait_closed()
            except OSError:
                pass

    async def worker(self, host, port):
        self.assertEqual((host, port), ("127.0.0.1", 9528))
        (read, write), (peer, sink) = await pair()
        self.writers.extend((write, sink))
        self.tasks.append(asyncio.create_task(self.engine(peer, sink)))
        return read, write

    async def engine(self, peer, sink):
        header = await peer.readuntil(b"\r\n\r\n")
        n = int(header.split(b"Content-Length: ")[1].split(b"\r\n")[0])
        body = await peer.readexactly(n)
        self.requests.append((header, body))
        obj = json.loads(body)
        protocol = next(k for k, p in PATHS.items() if route(p, "magnitude").encode() in header)
        frames = stream_fixture(protocol, bool(obj.get("tools")))
        if protocol == "responses" and b"hold-open" in body:
            frames[0]["response"] = {"id":"hold"}
            frames[-1]["response"]["id"] = "hold"
        sink.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
        for item in frames[:3]:
            sink.write(encode(item))
        await sink.drain()
        if b"stall" in body:
            self.first.set()
            if await peer.read() == b"":
                self.disconnected.set()
        else:
            sink.write(b"".join(map(encode, frames[3:])))
            if b"hold-open" in body:
                await sink.drain()
                if await peer.read() == b"":
                    self.disconnected.set()
        sink.close()

    async def send(self, proto, mode="schema", prompt="number", key=CLIENT, extra=b""):
        (reader, writer), server = await pair()
        self.writers.extend((writer, server[1]))
        self.tasks.append(asyncio.create_task(self.gateway.handle(*server)))
        body = json.dumps(payload(proto, "local", prompt, mode)).encode()
        auth = ("x-api-key: " if proto == "messages" else "Authorization: Bearer ") + key
        writer.write(f"POST {PATHS[proto]} HTTP/1.1\r\n{auth}\r\nContent-Type: application/json\r\n"
                     f"Content-Length: {len(body)}\r\n".encode() + extra + b"\r\n" + body)
        await writer.drain()
        return reader, writer

    async def test_stream_schema_tool_order_and_no_credential_passthrough(self):
        for proto in PATHS:
            for mode in ("schema", "tools"):
                with self.subTest(protocol=proto, mode=mode):
                    reader, _ = await self.send(proto, mode)
                    raw = await asyncio.wait_for(reader.read(), 10)
                    header, body = raw.split(b"\r\n\r\n")
                    self.assertIn(b"200 OK", header)
                    self.assertIn(b"X-Reflow-Queue-Ms", header)
                    worker_headers, _ = self.requests[-1]
                    self.assertNotIn(CLIENT.encode(), worker_headers)
                    self.assertIn(WORKER.encode(), worker_headers)
                    result = decode(sse(io.BytesIO(body)), proto)
                    if mode == "tools":
                        self.assertEqual([(c["name"], c["arguments"]) for c in result["calls"]],
                                         [("lookup", {"n": 4}), ("lookup", {"n": 7})])
                    else:
                        self.assertEqual(json.loads(result["text"]), {"n": 7})

    async def test_disconnect_and_followup_stream(self):
        for proto in PATHS:
            self.first.clear()
            self.disconnected.clear()
            reader, writer = await self.send(proto, prompt="stall")
            await asyncio.wait_for(self.first.wait(), 10)
            self.assertIn(b"data:", await reader.readuntil(b"\n\n"))
            writer.close()
            await asyncio.wait_for(self.disconnected.wait(), 10)
            recovery, _ = await self.send(proto)
            body = (await recovery.read()).split(b"\r\n\r\n")[1]
            self.assertEqual(json.loads(decode(sse(io.BytesIO(body)), proto)["text"]), {"n": 7})
        self.assertEqual(self.gateway.counters.cancelled, 3)
        self.assertEqual(len(self.requests), 6)

    async def test_client_closing_after_sse_terminal_is_not_cancelled(self):
        for proto in PATHS:
            self.disconnected.clear()
            reader, writer = await self.send(proto, prompt="hold-open")
            await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"),10)
            for _ in stream_fixture(proto,False):
                await asyncio.wait_for(reader.readuntil(b"\n\n"),10)
            writer.close()
            await asyncio.wait_for(self.disconnected.wait(),10)
        self.assertEqual(self.gateway.counters.cancelled,0)
        self.assertEqual(self.gateway.counters.responses_completed,1)
        self.assertEqual(self.gateway.counters.active,0)

    async def test_overload_and_queued_abort(self):
        _, first = await self.send("chat", prompt="stall")
        await asyncio.wait_for(self.first.wait(), 10)
        _, waiting = await self.send("chat", prompt="stall")
        async with asyncio.timeout(10):
            while self.gateway.counters.queued != 1:
                await asyncio.sleep(0.01)
        third, _ = await self.send("chat")
        self.assertIn(b"429 Too Many Requests", await third.read())
        waiting.close()
        async with asyncio.timeout(10):
            while self.gateway.counters.queued:
                await asyncio.sleep(0.01)
        first.close()
        await asyncio.wait_for(self.disconnected.wait(), 10)
        self.assertEqual(self.gateway.counters.rejected, 1)
        self.assertEqual(len(self.requests), 1)

    async def test_denials(self):
        for key, extra, status in [("invalid", b"", b"401"), (CLIENT, b"Origin: https://example.org\r\n", b"403"),
                                   (CLIENT, b"Transfer-Encoding: chunked\r\n", b"400"),
                                   (CLIENT, b"Authorization: Bearer h\r\n", b"400")]:
            reader, _ = await self.send("chat", key=key, extra=extra)
            self.assertIn(status, (await reader.read()).splitlines()[0])
        self.assertFalse(self.requests)


class Guardrails(unittest.TestCase):
    def test_response_id_binds_the_entire_stream(self):
        for first,last in ((None,None),("",""),(" "," "),(12,12),("resp_a","resp_b")):
            stream = stream_fixture("responses",False)
            stream[0]["response"]["id"] = first
            stream[-1]["response"]["id"] = last
            with self.assertRaisesRegex(ValueError,"response id"):
                decode(stream,"responses")

    def test_offline(self):
        for field in ("trust_remote_code", "tools_runtime", "file_url", "image_url", "chat_template"):
            with self.assertRaises(Problem):
                validate(json.dumps({"model": "m", "nested": [{field: "x"}]}).encode(), "m")
        with self.assertRaises(Problem):
            validate(b'{"model":"m","model":"n"}', "m")
        self.assertIsNone(endpoint("127.0.0.1", 9527))
        self.assertIsNone(endpoint("::1", 9527))
        for ip in ("0.0.0.0", "::", "192.168.1.12"):
            with self.assertRaises(ValueError):
                endpoint(ip, 9527)

    def test_reject_truncated_or_reordered_stream(self):
        for proto in PATHS:
            frames = stream_fixture(proto, True)
            with self.assertRaises(ValueError):
                decode(frames[:-1], proto)
            wrong = frames.copy()
            wrong[1], wrong[2] = wrong[2], wrong[1]
            with self.assertRaises((KeyError, ValueError)):
                decode(wrong, proto)
        self.assertEqual(decode_chunks(b"3\r\n123\r\n0\r\n\r\n"), b"123")
        with self.assertRaises(ValueError):
            decode_chunks(b"3\r\n12")
        with self.assertRaises(ValueError):
            list(sse(io.BytesIO(b'data: {}\n')))
