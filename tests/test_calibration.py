from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reflow.client import chat
from reflow import client
from reflow.plan import Workload


class ShortGeneration(unittest.TestCase):
    def test_length_exhaustion_is_not_a_successful_answer(self):
        for finish in ("stop", "length"):
            reply = [{"choices":[{"delta":{"content":"2"}, "finish_reason":finish}]},"[DONE]"]
            with patch("reflow.client.post",return_value=reply) as call:
                if finish == "stop":
                    self.assertEqual(list(chat(1, "local", "a", "1+1")),["2"])
                else:
                    with self.assertRaisesRegex(ValueError,"generation stopped"):
                        list(chat(1, "local", "a", "1+1"))
                self.assertFalse(call.call_args.args[3]["enable_thinking"])


class Measurements(unittest.TestCase):
    def record(self,answers):
        w=Workload(4096)
        info=dict(name="model",sha256="a"*64)
        status=dict(info,worker_sha256="b"*64,device="cpu",workload=asdict(w),engine="llama",session="first")
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            with (patch.object(client,"status_at",return_value=status),patch.object(client,"chat",side_effect=answers)):
                result=client.calibrate(home,10000,info,w,"cpu",len(answers))
            self.assertEqual(result,json.loads((home/"calibration.json").read_bytes()))
        return result

    def test_no_median_without_exact_answer_or_reply_disclosure(self):
        result=self.record([["No reply supplied."],["5"],ValueError("bad stream")])
        t=result["timing"]
        self.assertEqual(t["outcomes"],dict(correct=0,other_integer=1,unexpected_text=1,incomplete=1))
        self.assertIsNone(t["p50_accepted_ms"])
        self.assertNotIn("No reply supplied",json.dumps(result))
        self.assertNotIn("bad stream",json.dumps(result))
        self.assertIn("0/3",client.calibration_summary(t))
        self.assertIn("No correct-answer timing",client.calibration_summary(t))

    def test_median_excludes_fast_wrong_answers_and_reads_prior_format(self):
        result=self.record([["2"],["6 more"],["not a number"]])
        t=result["timing"]
        self.assertEqual(t["correct"],1)
        self.assertEqual(t["p50_accepted_ms"],result["rows"][0]["elapsed_ms"])
        self.assertIn("Median",client.calibration_summary(t))
        previous=dict(t)
        del previous["outcomes"]
        self.assertEqual(client.calibration_summary(t),client.calibration_summary(previous))


class StructuredFallback(unittest.TestCase):
    @staticmethod
    def events(text,reason="stop"):
        return iter([{"choices":[{"index":0,"delta":{"content":text},"finish_reason":reason}]},"[DONE]"])

    def record(self,answers,examples,*,weight=None):
        from reflow.models import CATALOG
        w=Workload(1024)
        info=dict(name="checked",sha256=weight or CATALOG["qwen3-06b"]["sha256"])
        state=dict(info,model=info["name"],worker_sha256="c"*64,device="cpu",workload=asdict(w),
                   engine="llama",session="same")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(client,"status_at",return_value=state), \
                 patch.object(client,"chat",side_effect=answers), \
                 patch.object(client,"post",side_effect=examples) as send:
                result=client.calibrate(Path(tmp),9831,info,w,"cpu",len(answers))
            self.assertEqual(result,json.loads((Path(tmp)/"calibration.json").read_bytes()))
        return result,[c.args[-1] for c in send.call_args_list]

    def test_reject_bad_schema_but_keep_both_actual_task_counts(self):
        from research.arithmetic import body,FIRST
        inputs=[["I think two"],["6 given"],["I think six"]]
        result,requests=self.record(inputs,[self.events('{"n":2}'),self.events('{"n":5}'),self.events('{"n":"6"}')])
        self.assertEqual(requests,[body("schema",a,b) for a,b in FIRST])
        main=result["timing"]
        follow=main["structured"]
        self.assertEqual((main["correct"],main["attempts"],main["total_attempts"]),(0,3,6))
        self.assertIsNone(main["p50_accepted_ms"])
        self.assertEqual(follow["outcomes"],dict(other_integer=1,unexpected_text=0,correct=1,incomplete=1))
        self.assertEqual(follow["p50_accepted_ms"],result["structured_rows"][0]["elapsed_ms"])
        self.assertGreaterEqual(main["calibration_seconds"],main["text_seconds"]+follow["calibration_seconds"])
        self.assertIn("0/3 text",client.calibration_summary(main))
        self.assertIn("1/3 JSON",client.calibration_summary(main))
        self.assertNotIn("I think",json.dumps(result))
        self.assertNotIn("prompt",json.dumps(result))

    def test_no_extra_work_after_failures_or_numeric_results_or_for_unrelated_weights(self):
        for reply,other in ((["2"],False),(["-3"],False),(ValueError("incomplete"),False),(["text"],True)):
            record,sent=self.record([reply],[],weight="d"*64 if other else None)
            self.assertEqual(sent,[])
            self.assertNotIn("structured",record["timing"])

    def test_incomplete_and_duplicate_fields_have_no_json_median(self):
        result,_=self.record([["a"],["b"],["c"]],[self.events('{"n":2}',"length"),
                            self.events('{"n":6,"n":6}'),self.events('{"n":true}')])
        timing=result["timing"]
        self.assertIsNone(timing["structured"]["p50_accepted_ms"])
        self.assertIn("No correct-answer timing",client.calibration_summary(timing))
