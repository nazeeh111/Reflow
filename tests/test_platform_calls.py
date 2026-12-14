import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

from reflow.server import validate
from research import platform_calls as p
from tools.report import render


def fixture():
    cfg=dict(p.SPEC,panel="a",revision="1"*40,system="win32",cpus=4,worker=p.WORKERS["win32"],device="cpu")
    data=[dict(configuration=cfg,id=p.identity(cfg)),dict(seed=99)]
    jobs=list(p.cases(99,"a"))
    for phase in ("before","after"):
        data.append(dict(start=phase,session_hash="f"*64,ready_s=10))
        for i in range(6):
            batch=[t for t,_ in jobs if t["phase"]==phase and t["round"]==i]
            if not batch:
                continue
            for task in batch:
                values=task["expected"]
                if len(values)==2 and task["variant"]=="isolated":
                    values=values[:1]
                calls=[dict(id_hash=p.identity(str(n)),n=n,right_function=True) for n in values]
                data.append(dict(offer=dict(task,calls=calls,http_status=200,queue_ms=.5,error=None,elapsed_s=2)))
            data.append(dict(round_end=i,host=dict(n=100,p99=2),memory=dict(samples=72,max_gap_s=.14,rss=3<<29,issue=None)))
        data.append(dict(end=phase,stable=True))
    return data


class Panel(unittest.TestCase):
    def test_held_out_same_user_arms_and_no_salt_reuse(self):
        previous=set()
        for panel in ("a","b"):
            tasks=list(p.cases(123,panel))
            self.assertEqual(len(tasks),144)
            self.assertEqual(len({b["cache_salt"] for _,b in tasks}),144)
            for i in range(0,len(tasks),2):
                pair=tasks[i:i+2]
                self.assertEqual({h["variant"] for h,_ in pair},set(p.POLICIES))
                requests=[]
                for header,body in pair:
                    self.assertNotEqual(header["expected"],[4,7])
                    api=header["api"]
                    validate(json.dumps(body).encode(),p.pilot.MODEL,responses=api=="responses")
                    self.assertEqual(header["request_id"],p.identity(body))
                    body.pop("cache_salt")
                    if header["variant"]=="order":
                        if api=="chat":
                            body["messages"].pop(0)
                        else:
                            body.pop("system" if api=="messages" else "instructions")
                    requests.append(body)
                self.assertEqual(*requests)
                code=p.identity(requests[0])
                self.assertNotIn(code,previous)
                previous.add(code)

    def test_every_offer_and_gate(self):
        data=fixture()
        report=p.grade(data)
        self.assertTrue(report["panel_pass"])
        self.assertEqual(report["groups"]["2"]["paired_95"],[6,6])
        self.assertFalse(report["serving_gain"])
        with tempfile.TemporaryDirectory() as folder:
            f=Path(folder)/"platform-calls.jsonl"
            f.write_bytes(b"".join(json.dumps(x).encode()+b"\n" for x in data))
            out=io.StringIO()
            render(f.parent,out)
            self.assertIn("END_LEDGER platform-calls.jsonl 156",out.getvalue())
        for mutation in ("lost","duplicate","type","late","bad sampling"):
            test=copy.deepcopy(data)
            row=next(x["offer"] for x in test if "offer" in x and x["offer"]["variant"]=="order"
                     and len(x["offer"]["calls"])==3)
            if mutation=="lost":
                row["calls"].pop()
            if mutation=="duplicate":
                row["calls"][1]["id_hash"]=row["calls"][0]["id_hash"]
            if mutation=="type":
                row["calls"][1]["n"]=True
            if mutation=="late":
                row["elapsed_s"]=61
            if mutation=="bad sampling":
                next(x["memory"] for x in test if "memory" in x)["max_gap_s"]=.6
            self.assertFalse(p.grade(test)["panel_pass"],mutation)
        data[1]["seed"]=100
        with self.assertRaises(ValueError):
            p.grade(data)

    def test_recovery_keeps_initial_seed_and_every_condition_except_revision(self):
        setup=Path(__file__).resolve().parents[1]/"evidence/serving/platform-windows-b-setup.jsonl"
        old,draw=map(p.strict_json,setup.read_bytes().splitlines())
        cfg=dict(old["configuration"],revision="2"*40)
        self.assertEqual(p.resume_seed(cfg),(p.file_hash(setup),draw["seed"]))
        with self.assertRaises(ValueError):
            p.resume_seed(dict(cfg,slots=2))

    def test_wait_for_actual_bound_port_and_identity(self):
        from tools.installed import announced_port
        weights,worker="a"*64,"b"*64
        ready=dict(host="127.0.0.1",port=43212,sha256=weights,worker_sha256=worker,session="test")
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"service-start.json"
            out.write_bytes(b"")
            self.assertIsNone(announced_port(out,weights,worker))
            out.write_bytes(b'{"port": 15')
            self.assertIsNone(announced_port(out,weights,worker))
            for change in (dict(port=0),dict(port=True),dict(sha256=worker),dict(host="0.0.0.0"),dict(session="")):
                out.write_text(json.dumps(dict(ready,**change))+"\n")
                with self.assertRaises(RuntimeError):
                    announced_port(out,weights,worker)
            out.write_text(json.dumps(ready)+"\n")
            self.assertEqual(announced_port(out,weights,worker),(43212,"test"))

    def test_recount_every_installed_order_panel(self):
        root=Path(__file__).resolve().parents[1]/"evidence"/"serving"
        for label,totals in (("mac-a",(54,69)),("mac-b",(57,72)),
                             ("windows-a",(45,72)),("windows-b",(66,72))):
            seq=list(map(p.strict_json,(root/("platform-"+label+".jsonl")).read_bytes().splitlines()))
            report=p.grade(seq)
            self.assertEqual(report,p.strict_json((root/("platform-"+label+"-summary.json")).read_bytes()))
            self.assertEqual(report["eligible"],label.startswith("windows"))
            self.assertEqual(report["panel_pass"],label=="windows-a")
            self.assertFalse(report["serving_gain"])
            self.assertEqual(tuple(report["groups"]["all"]["arms"][v]["correct"] for v in p.POLICIES),totals)
