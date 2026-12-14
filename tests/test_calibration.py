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
