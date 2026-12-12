from tools.codex_surface import surface
import json
import unittest


class CodexSurface(unittest.TestCase):
    def test_no_agent_text_in_report(self):
        request = {"input": [{"type":"message", "content":"test secret"}],
                   "instructions": "test secret", "tools": [{"type":"namespace","name":"functions",
                   "tools":[{"name":"lookup","type":"function","description":"test secret"}]}]}
        value = surface(request)
        self.assertNotIn("test secret", json.dumps(value))
        self.assertEqual(value["tool_groups"][0][2], [["function","lookup",[]]])
