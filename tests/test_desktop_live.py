from pathlib import Path
import unittest
from unittest.mock import patch

from tools import installed


class DesktopLaunch(unittest.TestCase):
    def test_ui_uses_installed_modules_at_a_disposable_location(self):
        root=Path("empty-test-root")
        for platform in ("linux","win32","darwin"):
            exe=Path("local")/"reflow.cmd"
            with patch("tools.installed.sys.platform",platform),patch("tools.installed.subprocess.run") as call:
                installed.drive_desktop(exe,root,{},root/"private")
            cmd=call.call_args.args[0]
            self.assertIn("-I",cmd)
            self.assertIn("-B",cmd)
            self.assertEqual(Path(cmd[-3]).name,"desktop_live.py")
            self.assertEqual(cmd[-1],str(root/"private"))
            self.assertEqual(call.call_args.kwargs["cwd"],root)
            self.assertTrue(call.call_args.kwargs["check"])
            self.assertEqual(cmd[0]=="xvfb-run",platform=="linux")
            if platform=="win32":
                self.assertEqual(cmd[-2],"local")
            else:
                self.assertIn("Resources" if platform=="darwin" else "usr",cmd[-2])
