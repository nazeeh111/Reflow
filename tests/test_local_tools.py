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
            for feature in ("image_generation", "tool_search", "multi_agent", "apps"):
                self.assertIn(f"features.{feature}=false", argv)
            self.assertNotIn("OPENAI_API_KEY", env)
            agent.undo(home)

    def test_no_hosted_tools_or_worker_overrides(self):
        for extra in ({"tools": [{"type": "image_generation"}]}, {"tools": [{"type": "web_search"}]},
                      {"extra_params": {"response_format": "text"}}):
            with self.assertRaises(Problem):
                validate(json.dumps(dict(extra, model="local")).encode(), "local")
