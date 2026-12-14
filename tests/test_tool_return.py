"""Full exchanges with split wire events. Live checks use the actual workers."""
from copy import deepcopy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reflow.server import validate
from research import tool_return as study
from tests.test_gateway import stream_fixture
from tools.report import render


def stream(api, codes):
    first, second = '{"first":'+json.dumps(codes[0])+',', '"second":'+json.dumps(codes[1])+'}'
    def replace(value):
        if isinstance(value, list):
            return [replace(x) for x in value]
        if isinstance(value, dict):
            return {k:replace(v) for k,v in value.items()}
        return {'{"n":':first,'7}':second,'{"n":7}':first+second}.get(value,value)
    return replace(stream_fixture(api,False))


def exercise(api,codes,first=None,second=None):
    sent = []
    def post(port,key,path,body,timeout,observation):
        sent.append((path,validate(json.dumps(body).encode(),study.MODEL,responses=api=="responses")))
        observation.update(http_status=200,queue_ms=.001)
        if len(sent)==1:
            yield from (stream_fixture(api,True) if first is None else first)
        else:
            yield from (stream(api,codes) if second is None else second)
    with patch.object(study,"post",post):
        row=study.exchange(1,"fixture",api,codes)
    row["elapsed_s"]=1
    return row,sent


def ledger():
    cfg=dict(study.SPEC,revision="c"*40,host="test CPU",cpus=4,binaries=dict(magnitude="a"*64,llama="b"*64))
    log=[dict(configuration=cfg,id=study.identity(cfg)),dict(draw=123)]
    rows=[exercise(proto,pair)[0] for proto,pair in study.draw(123)]
    reading=dict(rss_complete=True,sampler_error=None,max_rss_gap_s=.05,
                 rss_samples=360,rss=1<<30,host={"p99":1,"n":360})
    for engine in study.ENGINES:
        log.append(dict(worker=dict(engine=engine,ready_s=1,stable=True,error=None,
                                    reading=reading.copy(),rows=deepcopy(rows))))
    return log+[dict(verified_end=True)]


class ReturnResults(unittest.TestCase):
    def test_two_rounds_match_each_wire_contract(self):
        for api,path in study.PATHS.items():
            row,sent=exercise(api,[349,271])
            self.assertEqual(row["error"],None)
            self.assertEqual(row["value"],[349,271])
            self.assertEqual([p for p,_ in sent],[path,path])
            body=sent[1][1]
            self.assertNotIn("tools",body)
            self.assertNotIn("349",json.dumps(sent[0][1]))
            self.assertNotIn("271",json.dumps(study.SCHEMA))
            if api=="chat":
                messages=body["messages"]
                self.assertEqual([m["role"] for m in messages],["user","assistant","tool","tool","user"])
                reply=messages[2:4]
                ids=[m["id"] for m in messages[1]["tool_calls"]]
                key="tool_call_id"
                schema=body["response_format"]["json_schema"]["schema"]
            elif api=="responses":
                items=body["input"]
                self.assertEqual([m["type"] for m in items[1:-1]],["function_call"]*2+["function_call_output"]*2)
                self.assertFalse(body["store"])
                ids=[m["call_id"] for m in items[1:3]]
                self.assertEqual(ids,["call0","call1"])
                reply=items[3:5]
                key="call_id"
                schema=body["text"]["format"]["schema"]
            else:
                messages=body["messages"]
                self.assertEqual([m["role"] for m in messages],["user","assistant","user"])
                self.assertEqual([m["type"] for m in messages[-1]["content"]],["tool_result","tool_result","text"])
                ids=[m["id"] for m in messages[1]["content"]]
                reply=messages[-1]["content"][:2]
                key="tool_use_id"
                schema=body["output_config"]["format"]["schema"]
            self.assertEqual(schema,study.SCHEMA)
            self.assertEqual([m[key] for m in reply],ids)
            self.assertEqual([t["id_hash"] for t in row["calls"]],list(map(study.identity,ids)))
            self.assertEqual([t["code"] for t in row["bindings"]],[349,271])
            reply[0][key],reply[1][key]=ids[::-1]
            with self.assertRaises(ValueError):
                study.bindings(api,body,row["calls"])

    def test_truncated_output_or_missing_calls_never_pass(self):
        for api in study.PATHS:
            for bad in (stream_fixture(api,True)[:-1],stream_fixture(api,False)):
                row,sent=exercise(api,[534,867],first=bad)
                self.assertEqual(len(sent),1)
                self.assertTrue(row["error"])
            for bad in (stream(api,[534,867])[:-1],stream(api,[True,867]),stream_fixture(api,True)):
                row,sent=exercise(api,[534,867],second=bad)
                self.assertEqual(len(sent),2)
                self.assertTrue(row["error"])
                self.assertIsNone(row["value"])
            first=study.decode(stream_fixture(api,True),api)
            first["calls"][1]["id"]=first["calls"][0]["id"]
            with self.assertRaises(ValueError):
                study.followup(api,study.MODEL,first,[534,867])

    def test_full_denominator_including_rejection_and_wrong_answers(self):
        data=ledger()
        info=study.grade(data)
        self.assertEqual(sum(s["credit"] for s in info["magnitude"]["by_api"].values()),18)
        rows=data[2]["worker"]["rows"]
        rows[0]["value"].reverse()
        rows[1].update(elapsed_s=61)
        rows[2]["requests"][-1].update(complete=False,http_status=429,queue_ms=None)
        rows[2].update(error="ValueError",value=None)
        data[3]["worker"]["reading"]["rss_complete"]=False
        info=study.grade(data)
        self.assertEqual(info["magnitude"]["rejected"],1)
        self.assertEqual(info["magnitude"]["late"],1)
        for arm,credit in zip(study.ENGINES,[15,0]):
            self.assertEqual(info[arm]["requests"],36)
            self.assertEqual(sum(s["credit"] for s in info[arm]["by_api"].values()),credit)
            self.assertEqual(sum(s["offers"] for s in info[arm]["by_api"].values()),18)
        with TemporaryDirectory() as t:
            path=Path(t)/"tool-return.jsonl"
            path.write_bytes(b"".join(study.compact(r).encode()+b"\n" for r in data))
            out=io.StringIO()
            render(path.parent,out)
            self.assertIn("END_LEDGER tool-return.jsonl 5",out.getvalue())

    def test_mixed_up_ledger_rejected(self):
        data=ledger()
        for change in (lambda d:d.pop(),lambda d:d[1].update(draw=234),lambda d:d[2]["worker"]["rows"].pop(),
                       lambda d:d[3]["worker"]["rows"][0]["bindings"].reverse(),
                       lambda d:d[3]["worker"]["rows"][0]["requests"][0].update(body_hash="c"*64),
                       lambda d:d[3]["worker"]["rows"][0].update(elapsed_s=float("nan")),
                       lambda d:d[3]["worker"]["rows"][0].update(value=[True,345])):
            mutated=deepcopy(data)
            change(mutated)
            with self.assertRaises(ValueError):
                study.grade(mutated)

    def test_recorded_mixed_protocol_exchange_with_actual_workers(self):
        root = Path(__file__).resolve().parents[1]/"evidence"/"serving"
        data=list(map(study.strict_json,(root/"tool-return.jsonl").read_bytes().splitlines()))
        result=study.grade(data)
        self.assertEqual(result,study.strict_json((root/"tool-return-summary.json").read_bytes()))
        pairs=study.draw(data[1]["draw"])
        self.assertEqual(pairs[0][1],[673,290])
        self.assertEqual(len({v for _,codes in pairs for v in codes}),12)
        for src in data[2:4]:
            arm=src["worker"]
            summary=result[arm["engine"]]
            self.assertTrue(summary["eligible"])
            self.assertEqual((summary["requests"],summary["rejected"],summary["incomplete"],summary["late"]),
                             (36,0,0,0))
            for api,values in summary["by_api"].items():
                self.assertEqual(set(values.values()),{6})
                observed=[r["value"] for r in arm["rows"] if r["api"]==api]
                self.assertEqual(observed,[codes for route,codes in pairs if route==api])
            for row in arm["rows"]:
                self.assertTrue(all(q["complete"] and q["http_status"]==200 for q in row["requests"]))
                self.assertEqual([b["id_hash"] for b in row["bindings"]],[c["id_hash"] for c in row["calls"]])
