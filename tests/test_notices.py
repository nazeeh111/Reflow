import json
from pathlib import Path
import tempfile
import unittest

from tools.notices import collect, write


class Attribution(unittest.TestCase):
    def test_event_identity_and_public_notices(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            spec = p / "Cargo.toml"
            spec.write_text('[package]\nname="example"\nversion="1"\nlicense="MIT"\n')
            (p / "LICENSE-MIT").write_text("copyright example")
            (p / "config").write_text("not part of a license")
            msg = json.dumps(dict(reason="compiler-artifact", package_id="registry+example",
                                  manifest_path=str(spec)))
            lock = {"package": [dict(name="example", version="1", checksum="a"*64, source="registry+example")]}
            inventory = collect([msg, msg], lock)
            self.assertEqual(len(inventory), 1)
            out = p / "out.txt"
            write(inventory, out)
            self.assertIn("copyright example", out.read_text())
            self.assertNotIn("not part", out.read_text())
            self.assertNotIn(str(p), out.read_text())
            with self.assertRaises(ValueError):
                collect([msg], {"package":[]})
