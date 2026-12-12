import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("win_install", Path(__file__).parents[1]/"packaging/windows.py")
win = importlib.util.module_from_spec(spec)
spec.loader.exec_module(win)


class WindowsSetup(unittest.TestCase):
    def test_fresh_upgrade_preserve_and_undo(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            app = base / "app"
            app.mkdir()
            payload = app / "reflow.cmd"
            desktop = base / "Start Menu"
            destination = base / "Programs"
            for version in ("one", "two"):
                payload.write_text(version)
                (app / win.MARKER).write_text(json.dumps(win.files(app)))
                win.setup(app, destination, desktop)
                self.assertTrue((desktop / "Reflow.cmd").is_file())
                self.assertEqual((destination / "Reflow/reflow.cmd").read_text(), version)
            foreign = destination / "Reflow/settings"
            foreign.write_text("preserve")
            with self.assertRaises(ValueError):
                win.setup(app, destination, desktop, remove=True)
            self.assertEqual(foreign.read_text(), "preserve")
            foreign.unlink()
            win.setup(app, destination, desktop, remove=True)
            self.assertFalse((destination / "Reflow").exists())
            self.assertFalse((desktop / "Reflow.cmd").exists())
