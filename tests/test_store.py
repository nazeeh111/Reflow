import hashlib
import io
import json
import os
import struct
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from reflow import agent
from reflow.cli import main
from reflow.engine import launch
from reflow.models import (CATALOG, GiB, Library, check_source, digest, fetch_part, inspect_gguf,
                           private_dir, token)
from reflow.plan import Workload, estimate


def encoded(s):
    return struct.pack("<Q", len(s)) + s.encode()


def fixture(extra=(), arch="qwen3"):
    fields = [("general.architecture", arch), ("general.license", "apache-2.0"),
              (arch+".block_count", 28), (arch+".attention.head_count", 16),
              (arch+".attention.head_count_kv", 8), (arch+".attention.key_length", 128),
              (arch+".embedding_length", 1024), (arch+".context_length", 40960), *extra]
    data = struct.pack("<4sIQQ", b"GGUF", 3, 1, len(fields))
    for name, value in fields:
        data += encoded(name)
        if isinstance(value, str):
            data += struct.pack("<I", 8) + encoded(value)
        else:
            data += struct.pack("<II", 4, value)
    data += encoded("tensor") + struct.pack("<IQIQ", 1, 4, 0, 0)
    return data.ljust((len(data)+31)//32*32, b"\0") + bytes(16)


class Transfer(io.BytesIO):
    def __init__(self, data, status=200, **headers):
        super().__init__(data)
        self.status = status
        self.headers = headers

    def open(self, request, timeout):
        self.request = request
        return self

    def geturl(self):
        return "https://huggingface.co/sample.gguf"


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.lib = Library(self.home)
        self.src = self.home / "trusted.gguf"
        self.src.write_bytes(fixture())
        self.sha = digest(self.src)

    def test_import_real_shape_and_readback(self):
        info = self.lib.install("local", "Apache-2.0", self.sha, self.src)
        self.assertEqual(info["kv_bytes"], 114688)
        self.assertEqual(self.lib.load("local"), info)
        self.assertEqual(info, self.lib.install("local", "Apache-2.0", self.sha, self.src))
        self.lib.path("local").write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            self.lib.load("local")
        self.assertEqual(digest(self.src), self.sha)

    def test_reject_foreign_files_or_identity(self):
        for name, license_id, sha in (("..", "MIT", self.sha), ("bad", "MIT", self.sha),
                                      ("a", "Apache-2.0", "0" * 64), ("abc", "", self.sha)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.lib.install(name, license_id, sha, self.src)
        for data in (b"GGUF", b"print('oops')", fixture(arch="unknown"),
                     fixture([("auto_map", "run")]), fixture([("general.license", "mit")]),
                     fixture([("split.count", 3)]), fixture()[:-16]):
            self.src.write_bytes(data)
            with self.assertRaises(ValueError):
                self.lib.install("bad", "Apache-2.0", digest(self.src), self.src)
            self.assertFalse(self.lib.path("bad").exists())

    def test_reject_link_and_unprotected_secrets(self):
        target = self.home / "linked.gguf"
        target.hardlink_to(self.src)
        with self.assertRaises(ValueError):
            inspect_gguf(target)
        target.unlink()
        key = token(self.home)
        self.assertEqual(len(key), 64)
        self.assertEqual(key, token(self.home))
        path = self.home/"server.key"
        target.hardlink_to(path)
        with self.assertRaises(ValueError):
            token(self.home)
        target.unlink()
        self.assertEqual(key,token(self.home))
        if os.name=="posix":
            target.symlink_to(self.src)
            with self.assertRaises(ValueError):
                inspect_gguf(target)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                token(self.home)

    def test_model_directory_link_cannot_redirect_an_import(self):
        base=self.lib.root
        other=private_dir(base/"keep")
        alias=base/"redirect"
        if os.name=="nt":
            # A local junction works without enabling developer mode.
            subprocess.run(["cmd.exe","/d","/c","mklink","/J","redirect","keep"],
                           cwd=base,capture_output=True,check=True)
        else:
            alias.symlink_to(other,target_is_directory=True)
        self.assertTrue(alias.samefile(other))
        with self.assertRaises(ValueError):
            self.lib.install("redirect","Apache-2.0",self.sha,self.src)
        self.assertEqual(list(other.iterdir()),[])

    def test_disk_budget_credits_existing_verified_destination_and_partial(self):
        from types import SimpleNamespace
        from reflow.cli import describe
        data = self.src.read_bytes()
        name = "qwen3-06b"
        spec = dict(CATALOG[name], max_bytes=len(data), sha256=self.sha)
        with patch.dict(CATALOG, {name:spec}), \
                patch("reflow.plan.shutil.disk_usage",return_value=SimpleNamespace(free=len(data)-32)):
            plan = lambda: describe(self.home, name, Workload(), "cpu", ram=8*GiB, download=True)
            self.assertEqual(plan()["fit"], "over-budget")
            stage = self.lib.path(name).parent / (self.sha+".part")
            stage.write_bytes(data[:64])
            staged = plan()
            self.assertEqual(staged["partial_bytes"], 64)
            self.assertEqual(staged["disk_needed"], len(data)-64)
            self.assertEqual(staged["fit"], "likely")
            source = Transfer(data[64:], 206, **{"Content-Range":f"bytes 64-{len(data)-1}/{len(data)}"})
            self.lib.install(name, "Apache-2.0", self.sha, opener=source)
            self.assertEqual(source.request.get_header("Range"), "bytes=64-")
            self.assertEqual(plan()["disk_needed"], 0)
            self.assertEqual(self.lib.load(name)["sha256"], self.sha)
            self.lib.path(name).write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                plan()

    def test_maximum_length_corrupt_partial_restarts_from_valid_response(self):
        data = self.src.read_bytes()
        spec = dict(max_bytes=len(data), sha256=self.sha, url=Transfer(b"").geturl())
        part = self.home / "interrupted.part"
        part.write_bytes(b"X"*len(data))
        with self.assertRaises(ValueError):
            fetch_part(part, spec, Transfer(b"",status=500))
        self.assertEqual(part.read_bytes(),b"X"*len(data))
        response = Transfer(data)
        fetch_part(part, spec, response)
        self.assertIsNone(response.request.get_header("Range"))
        self.assertEqual(part.read_bytes(),data)

    def test_resume_interrupt_and_no_ranges(self):
        data = self.src.read_bytes()
        spec = {"max_bytes": len(data)+16, "sha256": self.sha, "url": Transfer(b"").geturl()}
        part = self.home / "transfer.part"
        with self.assertRaises(EOFError):
            fetch_part(part, spec, Transfer(data[:8], **{"Content-Length": str(len(data))}))
        self.assertEqual(part.read_bytes(), data[:8])
        invalid = Transfer(data[8:], 206, **{"Content-Range": f"bytes 9-{len(data)-1}/{len(data)}"})
        with self.assertRaises(ValueError):
            fetch_part(part, spec, invalid)
        self.assertEqual(part.read_bytes(), data[:8])
        response = Transfer(data[8:], 206, **{"Content-Range": f"bytes 8-{len(data)-1}/{len(data)}"})
        fetch_part(part, spec, response)
        self.assertEqual(response.request.get_header("Range"), "bytes=8-")
        self.assertEqual(part.read_bytes(), data)
        part.write_bytes(b"stale")
        fetch_part(part, spec, Transfer(data))
        self.assertEqual(part.read_bytes(), data)
        part.write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            fetch_part(part, spec, Transfer(b"corrupt"))
        self.assertFalse(part.exists())

    def test_confirmed_end_below_upper_bound_restarts_once_and_verifies(self):
        from urllib.error import HTTPError
        from unittest.mock import Mock
        name = "qwen3-06b"
        data = self.src.read_bytes()
        spec = dict(CATALOG[name], max_bytes=len(data)+16, sha256=self.sha)
        part = self.lib.path(name).parent / (self.sha+".part")
        part.write_bytes(data[:-1]+b"x")
        stopped = HTTPError(spec["url"],416,"range",{"Content-Range":f"bytes */{len(data)}"},io.BytesIO())
        origin = Mock()
        origin.open.side_effect = [stopped, Transfer(data, **{"Content-Length":str(len(data))})]
        with patch.dict(CATALOG,{name:spec}):
            self.lib.install(name,"Apache-2.0",self.sha,opener=origin)
            self.assertEqual(self.lib.load(name)["sha256"],self.sha)
        self.assertFalse(part.exists())
        self.assertTrue(stopped.closed)
        self.assertEqual([c.args[0].get_header("Range") for c in origin.open.call_args_list],
                         [f"bytes={len(data)}-",None])
        self.assertTrue(all(c.args[0].full_url==spec["url"] for c in origin.open.call_args_list))

    def test_restart_requires_confirmed_range_and_safe_replacement(self):
        from unittest.mock import Mock
        data = self.src.read_bytes()
        spec = dict(max_bytes=len(data)+16,sha256=self.sha,url=Transfer(b"").geturl())
        part = self.home/"end.part"
        original = b"x"*(len(data)+1)
        part.write_bytes(original)
        for field in ("", "bytes */0","bytes 0-2/3",f"bytes */{len(original)+1}"):
            rejected = Transfer(b"",416,**{"Content-Range":field})
            with self.assertRaisesRegex(ValueError,"confirm"):
                fetch_part(part,spec,rejected)
            self.assertTrue(rejected.closed)
            self.assertEqual(part.read_bytes(),original)
        for failure in (Transfer(b"",416), Transfer(b"",500),
                        Transfer(b"",200,**{"Content-Encoding":"gzip"}),
                        Transfer(b"",200,**{"Content-Length":str(spec["max_bytes"]+1)})):
            origin=Mock()
            origin.open.side_effect=[Transfer(b"",416,**{"Content-Range":f"bytes */{len(data)}"}),failure]
            with self.assertRaises(ValueError):
                fetch_part(part,spec,origin)
            self.assertEqual(origin.open.call_count,2)
            self.assertEqual(part.read_bytes(),original)
        origin=Mock()
        origin.open.side_effect=[Transfer(b"",416,**{"Content-Range":f"bytes */{len(data)}"}),Transfer(b"wrong")]
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            fetch_part(part,spec,origin)
        self.assertFalse(part.exists())

    def test_download_not_started_when_over_budget(self):
        import contextlib
        args = ["reflow", "--home", str(self.home), "fetch", "qwen3-06b", "--accept-license", "Apache-2.0"]
        with patch("sys.argv", args), patch("reflow.plan.available_ram", return_value=1024), \
                patch("reflow.models.fetch_part") as fetch, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(), 1)
            fetch.assert_not_called()

    def test_redirects(self):
        for url in ("http://huggingface.co/x", "file:///x", "https://huggingface.co.evil/x",
                    "https://127.0.0.1", "https://u:p@hf.co/x"):
            with self.assertRaises(ValueError):
                check_source(url)
        check_source("https://cas-bridge.xethub.hf.co/data")

    def test_estimates_and_no_gpu_claim(self):
        spec = CATALOG["qwen3-06b"]
        plan = estimate(spec, Workload(concurrency=4), 8*GiB)
        self.assertEqual(plan["kv"], 1879048192)
        self.assertEqual(plan["fit"], "likely")
        self.assertIsNone(plan["speed_prediction"])
        self.assertEqual(estimate(spec, Workload(), None)["fit"], "unknown")
        self.assertEqual(estimate(spec, Workload(), 8*GiB, device="cuda")["fit"], "unknown")
        self.assertEqual(estimate(spec, Workload(), 8*GiB, 1, "cuda")["fit"], "over-budget")
        self.assertEqual(estimate(spec, Workload(context=48000), 32*GiB)["fit"], "over-budget")
        with self.assertRaises(ValueError):
            Workload(concurrency=0)

    def test_agent_is_reversible_and_drift_safe(self):
        profile = agent.setup(self.home, "local", 9527)
        path = profile / "config.toml"
        before = path.read_bytes()
        config = tomllib.loads(before.decode())
        self.assertEqual(config["model_providers"]["reflow"]["base_url"], "http://127.0.0.1:9527/v1")
        self.assertEqual(agent.setup(self.home, "local", 9527), profile)
        with patch.dict(os.environ, {"OPENAI_API_KEY": "private", "HTTP_PROXY": "private"}):
            args, env = agent.command(self.home, "a task", "codex")
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("HTTP_PROXY", env)
            self.assertNotIn(token(self.home), repr(args) + before.decode())
        path.write_bytes(before + b"\n# user change")
        with self.assertRaises(ValueError):
            agent.undo(self.home)
        self.assertTrue(path.exists())
        path.write_bytes(before)
        (profile / "keep").write_text("mine")
        agent.undo(self.home)
        self.assertEqual((profile / "keep").read_text(), "mine")
        self.assertFalse(path.exists())

    def test_launch_is_local_and_pinned(self):
        key = self.home / "key"
        key.write_text("a"*64)
        info = {"engine": "llama", "name": "qwen-test"}
        with patch("reflow.engine.executable", return_value=Path("engine")), \
             patch.dict(os.environ, {"HF_TOKEN": "private", "LLAMA_ARG_HOST": "bad"}):
            cmd, env = launch(self.home, info, Workload(concurrency=3), "cpu", key, 9999, threads=1,
                              batch_threads=4)
            self.assertIn("12288", cmd)
            self.assertIn("--offline", cmd)
            self.assertNotIn("a"*64, cmd)
            self.assertNotIn("HF_TOKEN", env)
            self.assertNotIn("LLAMA_ARG_HOST", env)
            info["engine"] = "magnitude"
            cmd, env = launch(self.home, info, Workload(concurrency=2), "cpu", key, 9999, threads=2)
            self.assertEqual(env["REFLOW_CONVERSATIONS"], "2")
            self.assertEqual(env["REFLOW_CPU_WORKERS"], "2")
            self.assertIn("--no-projector", cmd)
            self.assertNotIn("--telemetry", cmd)
