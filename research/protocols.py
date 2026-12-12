"""Protocol assertions for live runs and local transport fixtures."""
import json

from reflow.client import strict_json

PATHS = {"chat": "/v1/chat/completions", "responses": "/v1/responses", "messages": "/v1/messages"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def decode(events, protocol):
    """Reconstruct emitted text and tool calls. A TCP EOF alone is not success."""
    calls, items, parts, text = {}, {}, {}, []
    started = done = finish = marker = False
    last_seq = -1
    response_id = None
    if protocol not in PATHS:
        raise ValueError("unsupported protocol")

    def register(index, cid, name):
        require(type(index) is int and index >= 0 and index not in calls, "invalid tool index")
        require(isinstance(cid,str) and cid.strip() and isinstance(name,str) and name.strip()
                and all(old["id"] != cid for old in calls.values()), "missing or duplicate tool")
        require(not calls or index > max(calls), "tool start order")
        calls[index] = dict(id=cid, name=name, arguments="")

    for event in events:
        if event == "[DONE]":
            require(not marker and finish and (protocol=="chat" or done and protocol=="responses"),
                    "premature or duplicate end")
            marker = True
            done = True
            continue
        require(isinstance(event, dict) and not done and not event.get("error"), "unexpected event")
        typ = event.get("type")
        if protocol == "chat":
            for choice in event["choices"]:
                require(choice.get("index", 0) == 0 and not finish, "unexpected choice")
                fragment = choice.get("delta") or {}
                text.append(fragment.get("content") or "")
                for call in fragment.get("tool_calls") or []:
                    i = call["index"]
                    fn = call.get("function") or {}
                    if i not in calls:
                        require(i == len(calls), "missing tool predecessor")
                        register(i, call.get("id"), fn.get("name"))
                    require(call.get("id") in (None, "", calls[i]["id"]), "tool id changed")
                    require(fn.get("name") in (None, "", calls[i]["name"]), "tool name changed")
                    calls[i]["arguments"] += fn.get("arguments") or ""
                if choice.get("finish_reason"):
                    require(choice["finish_reason"] == ("tool_calls" if calls else "stop"), "incomplete chat")
                    finish = True
        elif protocol == "responses":
            if "sequence_number" in event:
                require(event["sequence_number"] > last_seq, "non-monotonic event sequence")
                last_seq = event["sequence_number"]
            if typ == "response.magnitude_progress":
                continue
            if typ == "response.created":
                require(not started, "duplicate response")
                response_id = (event.get("response") or {}).get("id")
                require(isinstance(response_id,str) and response_id.strip(), "missing response id")
                started = True
                continue
            require(started, "missing response.created")
            i = event.get("output_index")
            if typ == "response.output_item.added":
                obj = event["item"]
                require(type(i) is int and i==len(items), "out-of-order item")
                require(isinstance(obj.get("id"),str) and obj["id"].strip()
                        and all(v[0]!=obj["id"] for v in items.values()), "missing or duplicate item id")
                items[i] = (obj["id"], obj["type"], False)
                if obj["type"] == "function_call":
                    register(i, obj["call_id"], obj["name"])
                    calls[i]["arguments"] = obj.get("arguments", "")
            elif typ == "response.output_item.done":
                require(i in items and not items[i][2], "item close out of order")
                obj = event["item"]
                require((obj.get("id"), obj.get("type")) == items[i][:2], "different output item")
                if i in calls:
                    require(parts.get(i) and obj["call_id"] == calls[i]["id"] and
                            obj["name"] == calls[i]["name"] and obj["arguments"] == calls[i]["arguments"],
                            "tool terminal mismatch")
                items[i] = (*items[i][:2], True)
            elif typ in ("response.function_call_arguments.delta", "response.function_call_arguments.done"):
                require(i in calls and not items[i][2] and not parts.get(i)
                        and event.get("item_id") == items[i][0], "unbound argument delta")
                if typ.endswith(".delta"):
                    calls[i]["arguments"] += event["delta"]
                else:
                    require(calls[i]["arguments"] == event["arguments"], "argument stream mismatch")
                    parts[i] = True
            elif typ == "response.output_text.delta":
                require(i in items and items[i][1:] == ("message", False)
                        and items[i][0] == event["item_id"], "unbound text delta")
                text.append(event["delta"])
            elif typ == "response.completed":
                require(items and all(v[2] for v in items.values()), "response has unfinished items")
                response = event["response"]
                require(response.get("id") == response_id, "changed response id")
                require(response["status"] == "completed", "response did not complete")
                terminal = response["output"]
                require([(o.get("id"),o.get("type")) for o in terminal]==[v[:2] for v in items.values()],
                        "output reordered or type changed")
                require([i for i,o in enumerate(terminal) if o["type"]=="function_call"]==list(calls),
                        "different terminal tool calls")
                for index, obj in enumerate(terminal):
                    if index in calls:
                        call = calls[index]
                        require((obj["call_id"], obj["name"], obj["arguments"]) ==
                                (call["id"], call["name"], call["arguments"]), "final tool changed")
                final = "".join(c["text"] for obj in terminal if obj.get("type") == "message"
                                for c in obj.get("content", []) if c.get("type") == "output_text")
                require(final == "".join(text), "final text changed")
                done = finish = True
            elif typ in ("response.failed", "response.incomplete", "error"):
                raise ValueError("response failed or incomplete")
        else:
            if typ == "ping":
                continue
            if typ == "message_start":
                require(not started, "duplicate message")
                started = True
                continue
            require(started, "missing message_start")
            i = event.get("index")
            if typ == "content_block_start":
                require(not finish and i == len(items) and all(v is None for v in items.values()),
                        "block start out of order")
                block = event["content_block"]
                items[i] = block["type"]
                if block["type"] == "tool_use":
                    register(i, block["id"], block["name"])
                    if block.get("input"):
                        calls[i]["arguments"] = json.dumps(block["input"])
                elif block["type"] == "text":
                    text.append(block.get("text", ""))
            elif typ == "content_block_delta":
                require(items.get(i) and not finish, "delta after close")
                delta = event["delta"]
                if delta["type"] == "text_delta":
                    require(items[i] == "text", "wrong text target")
                    text.append(delta["text"])
                elif delta["type"] == "input_json_delta":
                    require(items[i] == "tool_use", "wrong arguments target")
                    calls[i]["arguments"] += delta["partial_json"]
                else:
                    require(items[i] == "thinking", "unknown content")
            elif typ == "content_block_stop":
                require(items.get(i), "block closed before start")
                items[i] = None
            elif typ == "message_delta":
                require(all(v is None for v in items.values()) and not finish, "unfinished block")
                require(event["delta"].get("stop_reason") == ("tool_use" if calls else "end_turn"),
                        "unexpected stop reason")
                finish = True
            elif typ == "message_stop":
                require(finish, "message stopped before delta")
                done = True
            else:
                raise ValueError("unknown Messages event")
    require(done and finish, "truncated stream")
    result = []
    for call in calls.values():
        arguments = strict_json(call["arguments"] or "{}")
        require(isinstance(arguments,dict), "tool arguments must be an object")
        result.append(dict(call,arguments=arguments))
    return {"text":"".join(text), "calls":result}


def payload(protocol, model, prompt, mode="text", limit=128):
    result = {"model": model, "stream": True, "temperature": 0}
    if protocol == "responses":
        result.update(input=prompt, max_output_tokens=limit, store=False, reasoning={"effort": "none"})
    else:
        result.update(messages=[{"role": "user", "content": prompt}], max_tokens=limit)
        if protocol == "messages":
            result["thinking"] = {"type": "disabled"}
        else:
            result["enable_thinking"] = False
    schema = {"type": "object", "additionalProperties": False,
              "properties": {"n": {"type": "integer"}}, "required": ["n"]}
    if mode == "schema":
        if protocol == "chat":
            result["response_format"] = {"type": "json_schema",
                                         "json_schema": {"name": "number", "strict": True, "schema": schema}}
        elif protocol == "responses":
            result["text"] = {"format": {"type": "json_schema", "name": "number", "schema": schema,
                                         "strict": True}}
        else:
            result["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    if mode == "tools":
        desc = {"name": "lookup", "description": "Look up an integer", "parameters": schema}
        if protocol == "messages":
            result.update(tools=[{"name": "lookup", "description": desc["description"], "input_schema": schema}],
                          tool_choice={"type": "tool", "name": "lookup"})
        else:
            result.update(tools=[{"type": "function", "function": desc} if protocol == "chat" else
                                 {"type": "function", **desc}], tool_choice="required")
    return result
