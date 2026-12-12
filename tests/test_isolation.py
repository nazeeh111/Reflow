import unittest
from pathlib import Path
from unittest.mock import patch

from tools.offline_codex import isolation


class TestIsolation(unittest.TestCase):
    def simulated(self, interfaces, ipv4="", ipv6=""):
        def read(path):
            return {"route": "headers\n" + ipv4, "ipv6_route": ipv6}[path.name]
        with patch("tools.offline_codex.sys.platform", "linux"), \
             patch("tools.offline_codex.socket.if_nameindex", return_value=list(enumerate(interfaces))), \
             patch.object(Path, "read_text", read), patch.object(Path, "exists", return_value=True):
            return isolation()

    def test_namespace(self):
        self.assertTrue(self.simulated(["lo"], "lo 0100007F", "0000 lo\n"))
        self.assertFalse(self.simulated(["lo", "eth0"]))
        self.assertFalse(self.simulated(["lo"], "eth0 00000000"))
        self.assertFalse(self.simulated(["lo"], ipv6="0000 eth0"))
        self.assertFalse(self.simulated([]))
