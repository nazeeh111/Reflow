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

    def test_observed_live_desktops_include_incorrect_calibration_results(self):
        import json
        from research.package_calls import FILES
        from reflow.models import CATALOG
        p=Path(__file__).resolve().parents[1]/"evidence/qualification/desktop.json"
        data=json.loads(p.read_bytes())
        self.assertEqual(len(data["jobs"]),3)
        self.assertEqual({j["platform"] for j in data["jobs"]},set(FILES))
        self.assertEqual(len({j["worker"] for j in data["jobs"]}),3)
        for item in data["jobs"]:
            suffix,digest=FILES[item["platform"]]
            self.assertTrue(item["asset"].endswith(suffix))
            self.assertEqual(item["digest"],digest)
            self.assertEqual(item["weights"],CATALOG["qwen3-06b"]["sha256"])
            self.assertEqual((item["context"],item["slots"],item["mixed"]),(1024,1,12))
            self.assertEqual((item["cancelled"],item["responses_started"],item["responses_completed"]),(3,6,5))
            self.assertEqual((item["rejected"],item["calibration_correct"],item["calibration_attempts"]),(0,0,3))
            self.assertTrue(item["profile_undone"] and item["stopped"])
