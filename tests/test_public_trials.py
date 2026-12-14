import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools import public_trials as p
from tools.report import render


class PublishedTrials(unittest.TestCase):
    def fixture(self):
        raw=Path("evidence/serving/prefill-a.jsonl")
        rec=json.loads(raw.read_bytes().splitlines()[0])
        rec["configuration"]["padding"]="a"*4096
        body=(json.dumps(rec)+"\n").encode()
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,"w") as z:
            z.writestr("wave.jsonl",body)
            z.writestr("ignore.log","do not export")
        stream=io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/"wave.jsonl").write_bytes(body)
            render(folder,stream)
        buf=archive.getvalue()
        job=dict(file="wave.jsonl",bytes=len(buf),digest="sha256:"+hashlib.sha256(buf).hexdigest(),
                 revision=rec["configuration"]["revision"])
        return job,buf,body,stream.getvalue().splitlines()

    def test_public_bytes_only_and_exact_identity(self):
        job,buf,body,log=self.fixture()
        stamped=["2026-12-11T21:59:12.0001234Z "+s for s in log]
        lines=p.lines(("\r\n".join(stamped)+"\r\n").encode())
        prefixed="\n".join("live\tExport test results\t"+s for s in stamped)
        self.assertEqual(p.lines(prefixed.encode()),lines)
        self.assertEqual(p.extract(job,buf,["not a ledger",*lines,"not a ledger"]),body)
        for j,b,l in [(job,buf+b"x",log),(job,buf,log[:-1]),(job,buf,log+log),
                      (job,buf,log[:1]+log[2:]),(dict(job,revision="0"*40),buf,log)]:
            with self.assertRaises(ValueError):
                p.extract(j,b,l)

    def test_sensitive_fields_and_free_form_exceptions_stay_private(self):
        data='{"configuration":{"secret":"fixture"}}'
        raw=(data+"\n").encode()
        log=["LEDGER wave.jsonl %d %s"%(len(raw),hashlib.sha256(raw).hexdigest()),
             "RESULT 0 0 "+data,"END_LEDGER wave.jsonl 1"]
        with self.assertRaises(ValueError):
            p.observations(log,"wave.jsonl")
        self.assertEqual(p.diagnose(["ValueError: personal text","ignore this line",
                  'File "path/to/research/sampling.py", line 51, in verify',"OK"]),
                  ["ValueError",["research","sampling.py","51","verify"],"OK"])

    def test_windows_failure_locations_omit_accounts_and_messages(self):
        lines=["FAIL: test_grading (tests.test_scores.Trial.test_grading)",
               r'  File "D:\workspace\tests\test_scores.py", line 42, in test_grading',
               "PermissionError: private text", "FAIL: private (other.package.name)", "Ran 5 tests in 0.8s",
               "FAILED (failures=1)"]
        self.assertEqual(p.diagnose(lines),["test_grading",["tests","test_scores.py","42","test_grading"],
                                            "PermissionError","Ran 5 tests in 0.8s","FAILED (failures=1)"])
