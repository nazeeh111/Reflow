"""Counterexamples from review of the tool selection experiment."""
import copy
import unittest

from reflow.client import sse, strict_json
from research.protocols import decode
from tests.test_gateway import stream_fixture


class StreamIntegrity(unittest.TestCase):
    def test_duplicate_fields_cannot_choose_the_tool_result(self):
        for raw in ('{"n":80,"n":48}', '{"values":[{"x":1,"x":2}]}','{"v":NaN}'):
            with self.assertRaises(ValueError):
                strict_json(raw)
            with self.assertRaises(ValueError):
                list(sse([b"data: "+raw.encode()+b"\n",b"\n"]))
        for api in ("messages","chat"):
            events=stream_fixture(api,True)
            if api=="messages":
                events[2]["delta"]["partial_json"]='{"n":80,"n":'
            else:
                events[1]["choices"][0]["delta"]["tool_calls"][0]["function"]["arguments"]='{"n":80,"n":'
            with self.assertRaisesRegex(ValueError,"duplicate JSON"):
                decode(events,api)

    def test_changed_terminal_item_cannot_add_a_call(self):
        events=copy.deepcopy(stream_fixture("responses",True))
        msg={"type":"message","id":"m2","content":[]}
        events[-1:-1]=[
            {"type":"response.output_item.added","item":msg,"output_index":2},
            {"type":"response.output_item.done","item":msg,"output_index":2}]
        calls=events[-1]["response"]["output"]
        calls.append(msg)
        self.assertEqual(len(decode(events,"responses")["calls"]),2)
        calls[-1]=dict(calls[0],id="m2",call_id="c2")
        with self.assertRaisesRegex(ValueError,"type changed"):
            decode(events,"responses")
        calls.pop()
        with self.assertRaises(ValueError):
            decode(events,"responses")

    def test_a_second_end_marker_and_invalid_ids_fail(self):
        for api in ("chat","responses"):
            events=stream_fixture(api,True)
            if api=="responses":
                events.append("[DONE]")
            self.assertEqual(len(decode(events,api)["calls"]),2)
            with self.assertRaises(ValueError):
                decode(events+["[DONE]"],api)
        for bad in ("", " ", 1, False):
            events=stream_fixture("chat",True)
            events[1]["choices"][0]["delta"]["tool_calls"][0]["id"]=bad
            with self.assertRaises(ValueError):
                decode(events,"chat")
        events=stream_fixture("responses",True)
        adds=[e for e in events if e["type"]=="response.output_item.added"]
        adds[1]["item"]["id"]=adds[0]["item"]["id"]
        with self.assertRaisesRegex(ValueError,"duplicate item id"):
            decode(events,"responses")
