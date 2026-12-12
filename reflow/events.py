"""Observe terminal streaming events without changing proxied HTTP bytes."""
from __future__ import annotations

import json


class Completion:
    """One receipt per successful SSE response. Text mentions never count."""

    LIMIT = 4 << 20

    def __init__(self, chunked, protocol="responses"):
        if protocol not in ("chat", "responses", "messages"):
            raise ValueError("unknown SSE protocol")
        self.protocol = protocol
        self.chunked = chunked
        self.incoming = bytearray()
        self.line = bytearray()
        self.data = bytearray()
        self.created = False
        self.response_id = None
        self.done = False

    def feed(self, data):
        if self.done:
            return False
        try:
            if not self.chunked:
                return self.events(data)
            self.incoming.extend(data)
            while self.incoming:
                split = self.incoming.find(b"\r\n")
                if split < 0 and len(self.incoming) <= 128:
                    return False
                if not 0 < split <= 128:
                    raise ValueError()
                size = int(self.incoming[:split].split(b";", 1)[0], 16)
                if not 0 < size <= self.LIMIT:
                    raise ValueError()
                end = split + 2 + size
                if len(self.incoming) < end + 2:
                    return False
                if self.incoming[end:end+2] != b"\r\n":
                    raise ValueError()
                part = self.incoming[split+2:end]
                del self.incoming[:end+2]
                if self.events(part):
                    return True
        except (ValueError, TypeError, RecursionError):
            # This observer never changes the response forwarded to the client.
            self.done = True
        return False

    def events(self, data):
        self.line.extend(data)
        while (index := self.line.find(b"\n")) >= 0:
            value = self.line[:index].rstrip(b"\r")
            del self.line[:index+1]
            if value.startswith(b"data:"):
                self.data.extend(value[5:].lstrip(b" ") + b"\n")
                if len(self.data) > self.LIMIT:
                    raise ValueError()
            elif not value and self.data:
                if self.protocol == "chat":
                    # The sentinel must occupy a whole data record. It may
                    # also occur as ordinary text inside a model response.
                    self.done = self.data.strip() == b"[DONE]"
                    self.data.clear()
                    if self.done:
                        return True
                    continue
                event = json.loads(self.data)
                self.data.clear()
                if not isinstance(event, dict):
                    raise ValueError()
                kind = event.get("type")
                if self.protocol == "messages":
                    if kind == "message_start":
                        if self.created:
                            raise ValueError()
                        self.created = True
                    elif kind == "message_stop":
                        self.done = True
                        return self.created
                    elif kind == "error":
                        raise ValueError()
                    continue
                if kind in ("error", "response.failed", "response.incomplete"):
                    raise ValueError()
                if kind not in ("response.created", "response.completed"):
                    continue
                response = event.get("response")
                if not isinstance(response, dict):
                    raise ValueError()
                if kind == "response.created":
                    if self.created:
                        raise ValueError()
                    self.created = True
                    self.response_id = response.get("id")
                    if not isinstance(self.response_id,str) or not self.response_id.strip():
                        raise ValueError("missing response identity")
                else:
                    self.done = True
                    return (self.created and response.get("id") == self.response_id
                            and response.get("status") == "completed"
                            and isinstance(response.get("output"), list))
        if len(self.line) > self.LIMIT:
            raise ValueError()
        return False
