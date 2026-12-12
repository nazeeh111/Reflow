import json
import unittest

from reflow.events import Completion


def frame(**fields):
    return b"data: " + json.dumps(fields).encode() + b"\r\n\r\n"


BEGIN = frame(type="response.created", response={"id": "one", "status": "in_progress"})
END = frame(type="response.completed", response={"id": "one", "status": "completed", "output": []})
TEXT = frame(type="response.output_text.delta", delta="response.completed")


class Receipts(unittest.TestCase):
    def test_request_receipt_requires_actual_success(self):
        for stream in (BEGIN + TEXT, END, BEGIN + END[:-2], BEGIN + BEGIN + END,
                       BEGIN + frame(type="error") + END, BEGIN + END.replace(b"one", b"two"),
                       BEGIN + END.replace(b'"completed"', b'"failed"')):
            self.assertFalse(Completion(False).feed(stream))
        observer = Completion(False)
        self.assertFalse(observer.feed(BEGIN+TEXT))
        self.assertTrue(observer.feed(END))
        self.assertFalse(observer.feed(END))

    def test_event_split_across_http_chunks_and_reads(self):
        data = BEGIN + TEXT + END
        chunks = [data[i:i+7] for i in range(0, len(data), 7)]
        framed = b"".join(f"{len(chunk):x};ext=1\r\n".encode()+chunk+b"\r\n" for chunk in chunks)
        observer = Completion(True)
        self.assertEqual(sum(observer.feed(bytes([x])) for x in framed + b"0\r\n\r\n"), 1)
        for prefix in (b"zz\r\n", b"0\r\n\r\n", b"1\r\nX--", b"f000000\r\n"):
            self.assertFalse(Completion(True).feed(prefix + framed))

    def test_only_terminal_data_frames_end_a_stream(self):
        for protocol, beginning, body, end in (
            ("chat", b"", frame(choices=[{"delta":{"content":"[DONE]"}}]),b"data: [DONE]\n\n"),
            ("messages",frame(type="message_start"),frame(type="content_block_delta",text="message_stop"),
             frame(type="message_stop")),
        ):
            plain = Completion(False, protocol)
            self.assertFalse(plain.feed(beginning+body))
            self.assertTrue(plain.feed(end))
            self.assertFalse(plain.feed(end))
            data = beginning+body+end
            chunked = b"".join(b"1\r\n"+bytes([b])+b"\r\n" for b in data)
            observed = Completion(True,protocol)
            self.assertEqual(sum(observed.feed(bytes([v])) for v in chunked),1)
        self.assertFalse(Completion(False,"messages").feed(frame(type="message_stop")))

    def test_missing_or_empty_ids_never_count(self):
        for fields in ({},{"id":""},{"id":" "},{"id":5}):
            start=frame(type="response.created",response=fields)
            end=frame(type="response.completed",response=dict(fields,status="completed",output=[]))
            self.assertFalse(Completion(False).feed(start+end))
