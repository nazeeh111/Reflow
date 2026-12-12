import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from reflow.cli import describe
from reflow.engine import launch,select_backend
from reflow.models import CATALOG,GiB,token
from reflow.plan import Workload


class PortableChoice(unittest.TestCase):
    def test_same_file_without_prior_worker_calibration(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            work = Workload(4096,1)
            name = "qwen35-08b"
            original = describe(home,name,work,"cpu",ram=8*GiB)
            fallback = describe(home,name,work,"cpu",ram=8*GiB,portable=True)
            for k in ("sha256","workload","weights","license","kv","recurrent"):
                self.assertEqual(original[k],fallback[k])
            self.assertEqual((original["engine"],fallback["engine"]),("magnitude","llama"))
            self.assertIsNone(fallback["agent_observation"])
            self.assertIsNone(fallback["calibration"])
            self.assertIn("uncalibrated",fallback["assumptions"])
            self.assertEqual(CATALOG[name]["engine"],"magnitude")
            with self.assertRaises(ValueError):
                describe(home,name,work,"cpu",ram=8*GiB,portable=True,tuning_seconds=2)
            with self.assertRaises(ValueError):
                describe(home,name,work,"cuda",ram=8*GiB,portable=True)

    def test_select_only_explicit_known_architecture(self):
        flags = dict(CATALOG["qwen35-08b"],name="local")
        self.assertIs(select_backend(flags,"cpu",False),flags)
        with self.assertRaises(ValueError):
            select_backend(dict(flags,architecture="unknown"),"cpu",True)
        with tempfile.TemporaryDirectory() as d,patch("reflow.engine.executable",side_effect=lambda k,p:k):
            home = Path(d)
            token(home)
            calls = [launch(home,select_backend(flags,"cpu",v),Workload(),"cpu",home/"server.key",9000)
                     for v in (False,True)]
            (a,_),(b,env) = calls
            self.assertEqual((a[0],b[0]),("magnitude","llama"))
            self.assertEqual(a[a.index("--model")+1],b[b.index("--model")+1])
            self.assertNotIn("REFLOW_WORKER_KEY",env)
            self.assertIn("--offline",b)
            self.assertIn("--no-kv-offload",b)
