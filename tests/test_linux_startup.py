import json
from pathlib import Path
import tempfile
import unittest

from research import linux_startup as check
from reflow.conformance import check as client_check
from tests.test_gateway import stream_fixture
from reflow.server import validate


class LinuxStartup(unittest.TestCase):
    def test_preserve_both_failing_requests_and_order_ordinary_and_isolated_pairs(self):
        self.assertEqual(list(check.sequence(1)),[(None,False),(None,True),(2,False),(2,True)])
        self.assertEqual(list(check.sequence(2)),[(2,False),(2,True),(None,False),(None,True)])
        original={}
        for api in check.PATHS:
            def observe(body):
                original[api]=body
                return iter(stream_fixture(api,True))
            client_check(observe,api,check.MODEL,"tools")
        seed=check.strict_json((Path(__file__).resolve().parents[1]/"evidence/serving/repeat-linux-b.jsonl")
                               .read_bytes().splitlines()[1])["seed"]
        from research.linux_calls import jobs
        previous={}
        for task,body in jobs(seed,"b"):
            if task["expected"]==[80,10] and task["variant"]=="isolated":
                body.pop("cache_salt")
                previous[task["api"]]=body
        self.assertEqual(set(previous),set(check.PATHS))
        salts=set()
        for after in (False,True):
            items=list(check.bodies([523,641],after))
            self.assertEqual(len(items),36)
            for i in range(0,len(items),2):
                (a,x),(b,y)=items[i:i+2]
                self.assertEqual({a["route"],b["route"]},{"gateway","worker"})
                for t,v in ((a,x),(b,y)):
                    self.assertEqual(t["request_id"],check.identity(v))
                    validate(json.dumps(v).encode(),check.MODEL,responses=t["api"]=="responses")
                    if t["isolated"]:
                        self.assertNotIn(v["cache_salt"],salts)
                        salts.add(v.pop("cache_salt"))
                    if t["expected"]==[4,7]:
                        self.assertEqual(v,original[t["api"]])
                    if t["expected"]==[80,10]:
                        self.assertEqual(v,previous[t["api"]])
                self.assertEqual(x,y)
        self.assertEqual(len(salts),36)

    def test_trace_never_exposes_ids_paths_or_raw_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"example"
            rows=[dict(schema="tuning-trace/3",event="began",device={"units":2,"private":"do not publish"}),
                  dict(event="pinned",unit="sensitive",configuration={"block":1}),
                  dict(event="finished",unit="another",chosen={"configuration":{"block":2}})]
            path.write_text("".join(json.dumps(row)+"\n" for row in rows))
            report=check.profile(path)
            self.assertEqual((report["choices"],report["reported"]),(2,[("units",2)]))
            self.assertNotIn("sensitive",str(report))
            self.assertNotIn("private",str(report))
            self.assertNotIn("block",str(report))
