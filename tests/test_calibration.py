import unittest
from unittest.mock import patch
from reflow.client import chat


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
