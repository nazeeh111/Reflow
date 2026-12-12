import json
from pathlib import Path
import tempfile
import unittest

from reflow import agent
from reflow.server import Problem, validate


class LocalTools(unittest.TestCase):
    def test_codex_profile_disables_hosted_tools(self):
        with tempfile.TemporaryDirectory() as t:
            home = Path(t)
            agent.setup(home, "local", 9988)
            argv, env = agent.command(home, "Read a local file.", "/codex")
            self.assertIn('web_search="disabled"', argv)
            for feature in ("image_generation", "tool_search", "multi_agent", "apps", "goals", "default_mode_request_user_input"):
                self.assertIn(f"features.{feature}=false", argv)
            self.assertNotIn("OPENAI_API_KEY", env)
            agent.undo(home)

    def test_no_hosted_tools_or_worker_overrides(self):
        for extra in ({"tools": [{"type": "image_generation"}]}, {"tools": [{"type": "web_search"}]},
                      {"extra_params": {"response_format": "text"}}):
            with self.assertRaises(Problem):
                validate(json.dumps(dict(extra, model="local")).encode(), "local")

    def test_codex_function_namespace(self):
        first = {"type": "function", "name": "read", "parameters": {}}
        last = {"type": "function", "name": "list", "parameters": {}}
        def grouped(items, name="functions"):
            return {"type": "namespace", "name": name, "tools": items}
        def body(items):
            return json.dumps({"model": "local", "tools": items}).encode()
        raw = body([grouped([first]), last])
        self.assertEqual(validate(raw, "local", responses=True)["tools"], [first, last])
        with self.assertRaises(Problem):
            validate(raw, "local")
        for bad in ([first, grouped([first])], [grouped([last], "other")], [grouped([])],
                    [grouped([grouped([first])])], [grouped([{"type": "web_search", "name":"read"}])]):
            with self.assertRaises(Problem):
                validate(body(bad), "local", responses=True)

    def test_only_exact_noninteractive_helper_excluded(self):
        command = {"type": "function", "name": "exec_command"}
        member = {"type": "function", "name": "request_user_input"}
        declaration = {"type": "namespace", "name": "message_user", "tools": [member]}

        def request(items):
            return validate(json.dumps(dict(model="local", tools=items)).encode(), "local", responses=True)

        self.assertEqual(request([command, declaration])["tools"], [command])
        for items in ([declaration], [command, dict(declaration, tools=[dict(member, type="web_search")])],
                      [command, dict(declaration, tools=[member, member])]):
            with self.assertRaises(Problem):
                request(items)
