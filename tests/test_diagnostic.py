import json
import unittest

from tools.agent_diagnostic import classify


class Diagnostic(unittest.TestCase):
    def test_only_flags(self):
        request = {"input":[{"type": "message", "content":"secret"},
                            {"type":"function_call", "name":"exec_command",
                             "arguments":json.dumps({"cmd":"cat counts.txt secret"})},
                            {"type":"function_call_output", "output":"secret sandbox error: permission denied"}]}
        data = classify(request)
        self.assertEqual(data[0], {"call":"exec_command","cmd":True,"read":True,
                                   "explicit_permissions":False,"escalation_request":False,
                                   "workdir":False,"plain_read":False})
        self.assertIn("permission denied", data[1]["result_flags"])
        self.assertNotIn("secret", json.dumps(data))
