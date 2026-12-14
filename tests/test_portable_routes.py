"""Recheck every retained handler exchange and the first version's error."""
from collections import Counter
import json
from pathlib import Path
import unittest

from research import route_order as order
from research.measure import file_hash,identity
from reflow.protocols import PATHS,payload

ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=ROOT/"evidence/mac/native"


def read(name):
    return list(map(json.loads,(EVIDENCE/f"{name}.jsonl").read_bytes().splitlines()))


class NativeHandlers(unittest.TestCase):
    def test_actual_mixed_rounds_and_interrupted_reply(self):
        link=json.loads((EVIDENCE/"route-link.json").read_bytes())
        self.assertEqual(len(link["archives"]),14)
        self.assertEqual(link["cpp"],file_hash(ROOT/"research/portable_routes.cpp"))
        self.assertEqual(link["inputs"]["patch"],file_hash(ROOT/"runtime/llama.patch"))
        for name in ("routes","suite-default","suite-plain"):
            first,ready,*rows,last=read(name)
            self.assertEqual(len(rows),36)
            self.assertIs(first["http"],False)
            self.assertEqual(first["plan"]["fit"],"likely")
            self.assertEqual(first["inputs"]["binary"],link["binary"])
            self.assertEqual(first["inputs"]["server"],link["inputs"]["sha256"])
            self.assertEqual(first["inputs"]["model"],order.r.MODEL)
            self.assertEqual(first["inputs"]["driver"],"821a5d8bf154dc2ef65c4f265d15c1e209b3fbd93b655a52f99abff43101ea86"
                             if name=="routes" else file_hash(ROOT/"research/portable_routes.py"))
            self.assertGreater(ready["ready_s"],0)
            self.assertIs(last["stable"],True)
            self.assertLess(last["process_peak_rss"],first["plan"]["ram_needed"])
            self.assertLess(last["host_wake_ms"]["p99"],50)
            self.assertEqual([r["api"] for r in rows],list(PATHS)*12)
            self.assertEqual([(r["round"],r["api"],r["mode"]) for r in rows if not r["passed"]],
                             [] if name=="suite-plain" else [(0,"messages","tools")])
            self.assertEqual(len({(r["round"],r["api"],r["mode"]) for r in rows}),36)
            for r in rows:
                api=r["api"]
                case=r["mode"]
                calls=r["calls"]
                self.assertTrue(all(c["events"]>0 and c["status"]==200 and c["elapsed_s"]>0 for c in calls))
                if case=="cancel":
                    self.assertTrue(r["first_correct"] and r["initial"]==r["after"])
                    self.assertEqual([c["closed"] for c in calls],[False,True,False])
                    self.assertEqual(calls[0]["request"],calls[2]["request"])
                    self.assertNotEqual(calls[0]["request"],calls[1]["request"])
                else:
                    self.assertEqual([c["closed"] for c in calls],[False])
                if case=="tools":
                    self.assertEqual(calls[0]["request"],identity(order.query(api,"q4local")))
                if case=="schema":
                    self.assertEqual(calls[0]["request"],identity(payload(api,"q4local",
                                      "Return a JSON object with integer n equal to 7.","schema")))

    def test_diagnostic_first_calls_and_rebuilt_reader(self):
        for mode in ("default","plain"):
            raw=read("ordered-"+mode)
            self.assertEqual(len(raw),9)
            self.assertEqual([i for i,r in enumerate(raw) if not order.correct(r)],
                             [0] if mode=="default" else [])
            self.assertEqual(Counter(r["api"] for r in raw),dict.fromkeys(PATHS,3))
            self.assertEqual(raw[0]["arguments"],[4] if mode=="default" else [4,7])
        ledger=read("route-order")
        self.assertEqual(ledger[0]["inputs"]["driver"],
                         "355c7faa08a7d29804d55c920674e71be03720e145eb2510c69b5ee975ce3f6e")
        self.assertEqual(ledger[0]["inputs"]["binary"],read("routes")[0]["inputs"]["binary"])
        result=order.review(ledger)
        self.assertEqual((result["correct"],result["offers"],result["errors"]),(27,36,{"second missing":9}))
        for k,v in result["successes"].items():
            self.assertEqual(v,0 if k.startswith("default/") and k.endswith("/first") else 3)
