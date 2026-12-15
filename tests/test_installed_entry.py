"""Checks around the installed entry test. Physical launch checks run on each OS in CI."""
from pathlib import Path
import json
import os
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools import installed, installed_entry as entry, qualification


class InstalledEntry(unittest.TestCase):
    def test_only_the_expected_desktop_entry_is_launched(self):
        with tempfile.TemporaryDirectory() as tmp:
            contents=Path(tmp)
            app=contents/"Resources"
            app.mkdir()
            info=contents/"Info.plist"
            manifest=dict(CFBundleIdentifier="io.github.nazeeh111.reflow",CFBundleExecutable="Reflow")
            info.write_bytes(plistlib.dumps(manifest))
            self.assertEqual(entry.posix_entry("darwin",app),[str(contents/"MacOS/Reflow")])
            info.write_bytes(plistlib.dumps(dict(manifest,CFBundleExecutable="unexpected")))
            with self.assertRaises(ValueError):
                entry.posix_entry("darwin",app)
            file=contents/"reflow.desktop"
            spec="[Desktop Entry]\nType=Application\nName=Reflow\nExec=/usr/bin/reflow desktop"
            file.write_text(spec)
            self.assertEqual(entry.posix_entry("linux",app,file),["/usr/bin/reflow","desktop"])
            file.write_text(spec+" --unrecognized")
            with self.assertRaises(ValueError):
                entry.posix_entry("linux",app,file)

    def test_linux_launch_uses_unprivileged_loopback_namespace(self):
        root=Path("empty-root")
        pwd=SimpleNamespace(getpwuid=lambda uid: SimpleNamespace(pw_name="fixture"))
        with patch.object(installed.sys,"platform","linux"), patch.dict(installed.sys.modules,{"pwd":pwd}), \
             patch.object(os,"getuid",return_value=103,create=True), \
             patch.object(os,"geteuid",return_value=103,create=True), \
             patch.object(installed.subprocess,"run") as execute:
            installed.drive_desktop(Path("/usr/bin/reflow"),root,dict(PATH="/usr/bin"),root/"imported",entries=True)
        cmd=execute.call_args.args[0]
        self.assertEqual(cmd[:4],["sudo","-n","unshare","--net"])
        self.assertIn("runuser",cmd[6])
        self.assertIn("env -i",cmd[6])
        self.assertIn("ip link set lo up",cmd[6])
        self.assertEqual(cmd[8:11],["fixture","/usr/bin",str(root)])
        self.assertIn("xvfb-run",cmd)
        self.assertEqual(Path(cmd[-3]).name,"installed_entry.py")
        self.assertEqual(cmd[-2:],[str(Path("/usr/lib/reflow")),str(root/"imported")])

    def test_check_requires_a_full_replay_and_shutdown(self):
        results=[dict(wire=k,check=s,passed=True) for k in ("chat","messages","responses")
                 for s in ("text","schema","tools","cancel")]
        before=dict(model="checked",sha256="w",worker_sha256="binary",engine="llama",device="cpu",
                    session="first",workload=dict(context=1024,concurrency=1),counters=dict(cancelled=0,rejected=0))
        after=dict(before,counters=dict(cancelled=3,rejected=0))
        def verify(rows,final,closed=True):
            response=dict(stable=True,passed=True,mixed=True,worker="binary",sha256="w",results=rows)
            child=Mock()
            child.poll.return_value=None
            out=SimpleNamespace(returncode=0,stdout=json.dumps(response))
            with patch.object(entry,"closed",side_effect=[True,closed]),patch.object(entry,"token",return_value="stub"), \
                 patch.object(entry,"status_at",side_effect=[before,final]),patch.object(entry.subprocess,"Popen",return_value=child), \
                 patch.object(entry.subprocess,"run",return_value=out),patch.object(entry.sys,"platform","linux"):
                entry.headless(Path("reflow"),Path("empty-root"),"binary","w")
            child.terminate.assert_called_once()
        verify(results,after)
        for replies,state,shutdown in [(results[1:]+results[-1:],after,True),
                                      (results,dict(after,session="other"),True),
                                      (results,dict(after,counters=dict(cancelled=2,rejected=0)),True),
                                      (results,after,False)]:
            with self.assertRaises(ValueError):
                verify(replies,state,shutdown)

    def test_logger_never_credits_unobserved_isolation(self):
        valid=[f"Installed entry {name} {scope} "+"d"*64+" 12 3 closed"
               for name,scope in [("linux","loopback"),("darwin","local-file"),("win32","local-file")]]
        invalid=[valid[1].replace("local-file","loopback"),valid[0].replace("12 3","12 2"),
                 valid[0]+" raw extra",valid[2].replace("closed","open")]
        self.assertEqual(qualification.facts(valid+invalid),valid)
