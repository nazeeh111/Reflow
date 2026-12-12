import importlib.util
import json
import os
import subprocess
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

    def test_nested_marker_blocks_upgrade_and_removal(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            app,programs,shortcuts = (base/name for name in ("app","programs","shortcuts"))
            app.mkdir()
            (app/"Desktop.cmd").write_text("version 1")
            (app/win.MARKER).write_text(json.dumps(win.files(app)))
            win.setup(app,programs,shortcuts)
            nested = programs/"Reflow/backup"/win.MARKER
            nested.parent.mkdir()
            nested.write_text("keep this file")
            for remove in (False,True):
                with self.assertRaisesRegex(ValueError,"local changes"):
                    win.setup(app,programs,shortcuts,remove=remove)
                self.assertEqual(nested.read_text(),"keep this file")
                self.assertEqual((programs/"Reflow/Desktop.cmd").read_text(),"version 1")
                self.assertTrue((shortcuts/"Reflow.cmd").is_file())

    def test_setup_checks_directory_links_before_install_or_remove(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            app,programs,shortcuts=root/"app",root/"programs",root/"menu"
            app.mkdir()
            programs.mkdir()
            (app/"Desktop.cmd").write_text("original")
            (app/win.MARKER).write_text(json.dumps(win.files(app)))
            dest=programs/"Reflow"
            if os.name=="nt":
                subprocess.run(["cmd.exe","/d","/c","mklink","/J","Reflow",r"..\app"],
                               cwd=programs,capture_output=True,check=True)
            else:
                dest.symlink_to(app,target_is_directory=True)
            self.assertTrue(dest.samefile(app))
            for remove in (False,True):
                with self.assertRaisesRegex(ValueError,"linked installation"):
                    win.setup(app,programs,shortcuts,remove=remove)
                self.assertEqual((app/"Desktop.cmd").read_text(),"original")
                self.assertFalse(shortcuts.exists())
            with self.assertRaisesRegex(ValueError,"links"):
                win.files(programs)
