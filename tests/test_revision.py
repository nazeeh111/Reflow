"""Regression checks from independent review."""
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dataclasses import asdict

from reflow.client import calibrate
from reflow.cli import describe
from reflow.models import Library, digest, inspect_gguf
from reflow.plan import Workload
from reflow.server import validate, Problem
from tests.test_store import fixture, encoded


class Revisions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.lib = Library(self.home)

    def test_gguf_extents(self):
        source = self.home / "s.gguf"
        blob = fixture()
        head = bytearray(blob[:blob.index(encoded("tensor"))])
        struct.pack_into("<Q", head, 8, 2)
        def two(n, typ, offset):
            directory = head + encoded("first") + struct.pack("<IQIQ", 1, n, typ, 0)
            directory += encoded("second") + struct.pack("<IQIQ", 1, 4, 0, offset)
            return directory.ljust((len(directory)+31)//32*32, b"\0") + bytes(128)
        for invalid in (blob[:-1], blob[:-15], two(16, 0, 32), two(1, 66, 32),
                        two(30, 8, 64), two(32, 8, 32)):
            source.write_bytes(invalid)
            with self.assertRaises(ValueError):
                self.lib.install("short", "Apache-2.0", digest(source), source)
            self.assertFalse(self.lib.path("short").exists())
        source.write_bytes(two(32, 8, 64))
        self.assertEqual(inspect_gguf(source)["architecture"], "qwen3")

    def test_install_lock_dies_with_process(self):
        directory = self.lib.path("local").parent
        script = ("import os,sys;from pathlib import Path;from reflow.models import Library;"
                  "d=Path(sys.argv[1]);lib=Library(d);p=lib.path('local').parent;"
                  "ctx=lib._lock(p);ctx.__enter__();(p/'x.part').write_bytes(b'data');"
                  "print('locked',flush=True);sys.stdin.readline();os._exit(7)")
        with subprocess.Popen([sys.executable, "-c", script, str(self.home)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), b"locked")
                with self.assertRaises(RuntimeError), self.lib._lock(directory):
                    self.fail("concurrent writer")
            finally:
                child.stdin.close()
                child.wait(timeout=30)
        self.assertEqual(child.returncode, 7)
        with self.lib._lock(directory):
            self.assertEqual((directory / "x.part").read_bytes(), b"data")

    def test_calibration_tied_to_worker_and_threads(self):
        src = self.home / "trusted.gguf"
        src.write_bytes(fixture())
        info = self.lib.install("local", "Apache-2.0", digest(src), src)
        runtime = self.home / ("llama-server.exe" if os.name == "nt" else "llama-server")
        runtime.write_bytes(b"worker build one")
        w = Workload()
        status = dict(engine="llama", sha256=info["sha256"], device="cpu", workload=asdict(w),
                      threads=1, batch_threads=4, worker_sha256=digest(runtime), session="first")
        with patch("reflow.client.status_at", return_value=status), patch("reflow.client.chat", return_value=["2"]):
            report = calibrate(self.home, 10000, info, w, "cpu", 1)
        self.assertEqual(report["timing"]["correct"], 1)
        def read(threads, batch):
            return describe(self.home, "local", w, "cpu", ram=10<<30,
                            threads=threads, batch_threads=batch, bin_dir=self.home)["calibration"]
        self.assertEqual(read(1, 4), report["timing"])
        self.assertIsNone(read(2, 4))
        self.assertIsNone(read(1, 1))
        runtime.write_bytes(b"worker build two")
        self.assertIsNone(read(1, 4))
        with patch("reflow.client.status_at", side_effect=[status, dict(status, session="new")]), \
                patch("reflow.client.chat", return_value=["2"]), self.assertRaises(ValueError):
            calibrate(self.home, 10000, info, w, "cpu", 1)

    def test_schema_identifier_is_not_a_media_input(self):
        params = {"type": "object", "properties": {"file_id": {"type": "string"}}}
        obj = {"model": "local", "tools": [{"type": "function", "function":
               {"name": "lookup", "parameters": params}}]}
        self.assertEqual(validate(json.dumps(obj).encode(), "local"), obj)
        obj["messages"] = [{"role": "user", "content": [{"type": "input_file", "file_id": "abc"}]}]
        with self.assertRaises(Problem):
            validate(json.dumps(obj).encode(), "local")
