"""All checks are deterministic fixtures. No model response is substituted in a live job."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from reflow.models import CATALOG
from research import tool_order as study
from tools.report import render


def calls(values):
    return study.public_calls({"calls":[{"id":str(i),"name":"lookup","arguments":{"n":n}}
                                       for i,n in enumerate(values)]})


def fixture():
    cfg = dict(study.PLAN,network="Linux loopback only",revision="c"*40,host="test CPU",cpus=4,
               binaries={"magnitude":"a"*64,"llama":"b"*64})
    log = [dict(configuration=cfg,id=study.identity(cfg))]
    for i in range(study.ROUNDS):
        jobs=study.requests(88000+i)
        log.append(dict(draw=i,seed=88000+i))
        for engine in study.ENGINES if i%2==0 else study.ENGINES[::-1]:
            passes=[]
            for label in study.PASSES:
                rows=[]
                for item in jobs:
                    answer=item[2]
                    if engine=="magnitude" and len(answer)==2:
                        answer=answer[:1]
                    rows.append(dict(wire=study.wire(item),http_status=200,status="complete",
                                     elapsed_s=1,queue_ms=.3,calls=calls(answer)))
                reading=dict(rss_complete=True,sampler_error=None,max_rss_gap_s=.05,
                             rss_samples=180,rss=1<<30,host={"p99":1,"n":180})
                passes.append(dict(phase=label,rows=rows,reading=reading,stable=True))
            log.append(dict(worker=engine,index=i,error=None,boot_s=1,phases=passes))
    log.append(dict(verified_end=True))
    return log


class WorkerStudy(unittest.TestCase):
    def test_exact_order_and_integer_identity(self):
        self.assertEqual(CATALOG[study.MODEL]["sha256"],study.WEIGHTS)
        self.assertTrue(study.exact(calls([1,7]),[1,7]))
        for wrong in ([True,7],[1],[1.0,7],[7,1],[1,7,7],["1",7]):
            self.assertFalse(study.exact(calls(wrong),[1,7]))
        for field,value in (("id_hash",None),("id_hash",study.identity("0")),("lookup",False)):
            wrong=calls([1,7])
            wrong[1][field]=value
            self.assertFalse(study.exact(wrong,[1,7]))

    def test_full_denominator_bootstrap_and_export(self):
        data=fixture()
        stats=study.analyze(data)
        self.assertTrue(stats["complete"] and stats["qualifies_in_this_job"])
        self.assertFalse(stats["serving_gain"])
        self.assertEqual([stats["accounting"][e]["offers"] for e in study.ENGINES],[216,216])
        self.assertEqual([stats["accounting"][e]["credit"] for e in study.ENGINES],[144,216])
        self.assertEqual(stats["groups"]["first-mandatory-2"]["paired_95"],[3,3])
        with TemporaryDirectory() as t:
            f=Path(t)/"tool-order.jsonl"
            f.write_bytes(b"".join(json.dumps(row).encode()+b"\n" for row in data))
            out=io.StringIO()
            render(f.parent,out)
            self.assertIn("END_LEDGER tool-order.jsonl 20",out.getvalue())

    def test_pipe_failure_and_missing_samples_do_not_disappear(self):
        data=fixture()
        first=data[2]["phases"][0]
        first["reading"]["rss_complete"]=False
        first["rows"][0].update(status="rejected",http_status=429,calls=[])
        first["rows"][1].update(elapsed_s=61)
        stats=study.analyze(data)
        self.assertFalse(stats["qualifies_in_this_job"])
        self.assertFalse(stats["complete"])
        a=stats["accounting"]["magnitude"]
        self.assertEqual((a["rejected"],a["offers"],a["late"],a["invalid_passes"]),(1,216,1,1))
        self.assertEqual(a["credit"],132)

    def test_edited_or_truncated_records_fail(self):
        for change in (lambda d:d.pop(),lambda d:d[3]["phases"][0]["rows"].pop(),
                       lambda d:d[2]["phases"][0]["rows"][0].update(wire="bad"),
                       lambda d:d[4].update(seed=d[1]["seed"]),
                       lambda d:d[3].update(worker="magnitude")):
            data=fixture()
            change(data)
            with self.assertRaises(ValueError):
                study.analyze(data)
