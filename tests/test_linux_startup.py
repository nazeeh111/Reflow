import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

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

    def test_magnitude_native_paths_and_public_paths(self):
        routes={"chat":"/v1/chat/completions","responses":"/v1/responses","messages":"/anthropic/v1/messages"}
        for case,body in list(check.bodies([451,912],False))[:12]:
            api=case["api"]
            direct=case["route"]=="worker"
            def post(port,key,path,request,*,timeout,observation):
                observation.update(http_status=200,queue_ms=None if direct else .1)
                yield from stream_fixture(api,True)
            with patch("research.platform_calls.post",side_effect=post) as send:
                result=check.ask(1,"local",case,body,direct=direct)
                self.assertTrue(check.correct(result))
                self.assertEqual(send.call_args.args[2],routes[api] if direct else check.PATHS[api])
                self.assertEqual(send.call_args.args[3],body)

    def test_transport_errors_stay_distinct_from_wrong_answers(self):
        case,body=next((c,b) for c,b in check.bodies([127,309],False)
                       if c["api"]=="messages" and c["route"]=="worker")
        r=dict(case,http_status=404,error="ValueError",elapsed_s=.1,queue_ms=None,calls=[])
        record=dict(offer=r,correct=False)
        self.assertEqual(check.assess(record,case),"http_404")
        r.update(http_status=200,error=None,calls=[dict(right_function=True,n=4,id_hash="a"*64)])
        self.assertEqual(check.assess(record,case),"missing_second")
        record["correct"]=True
        with self.assertRaises(ValueError):
            check.assess(record,case)

    def test_original_order_and_probe_outcomes(self):
        from tests.test_package_calls import InstallerFindings
        evidence=Path(__file__).resolve().parents[1]/"evidence"
        jobs=check.strict_json((evidence/"qualification/linux-startup.json").read_bytes())
        receipts=check.strict_json((evidence/"runs.json").read_bytes())
        self.assertEqual([j["assignment"] for j in jobs],[1,2,3,4])
        self.assertEqual({j["run"] for j in jobs},{49273699702})
        traces=set()
        totals=check.Counter()
        for i,j in enumerate(jobs):
            key="serving/startup-host-"+"abcd"[i]+".jsonl"
            meta=receipts[key]
            self.assertEqual((meta["job"],meta["run"],meta["outcome"],meta["revision"]),
                             (j["id"],j["run"],j["conclusion"],check.ORIGINAL))
            self.assertEqual(j["stages"],["failure" if i<2 else "success","success"])
            self.assertEqual(InstallerFindings().recount(j),(45,3,6) if i<2 else (108,0,6))
            lines=j["observations"]
            verified="Verified Reflow-0.1.0-native-linux-amd64.deb "+check.SPEC["installer"]
            self.assertEqual(verified in lines,i>=2)
            self.assertIn("Installed hint linux "+check.WORKERS["linux"]+" False",lines)
            self.assertEqual([json.loads(x[14:]) for x in lines if x.startswith("Installed CPU ")],[j["cpu"]])
            self.assertTrue(check.valid_snapshot(j["cpu"]["inventory"]))
            path=evidence/key
            rows=list(map(check.strict_json,path.read_bytes().splitlines()))
            cfg=rows[0]["configuration"]
            self.assertEqual((cfg["assignment"],cfg["worker"],cfg["cpu"],cfg["available"]),
                             (j["assignment"],j["cpu"]["worker"],j["cpu"]["cpu"],j["cpu"]["available"]))
            report=check.review(rows)
            self.assertEqual(report,check.strict_json(path.with_name(path.stem+"-summary.json").read_bytes()))
            self.assertEqual((report["offers"],report["interruptions"],report["reference_signatures"]),(288,24,1))
            self.assertEqual(report["late"],0)
            self.assertEqual(report["native_messages_path"],"/v1/messages")
            self.assertEqual(report["groups"]["api"]["messages"]["http_404"],48)
            self.assertEqual(report["groups"]["function"]["fetch_entry"]["missing_second"],80)
            self.assertEqual(report["groups"]["function"]["lookup"]["missing_second" if i<2 else "correct"],80)
            self.assertEqual(report["groups"]["function"]["read_item"]["correct"],80)
            self.assertEqual(report["gateway_queue_ms"]["n"],144)
            for launch in report["launches"]:
                self.assertEqual(launch["os_threads"],20 if launch["limit"] is None else 18)
                self.assertEqual(launch["choices"],87)
                traces.add(launch["chosen"])
            totals.update(report["outcomes"])
        self.assertEqual(totals,dict(correct=480,http_404=192,missing_second=480))
        self.assertEqual(len(traces),1)

    def test_ledger_rejects_a_moved_call_or_lost_cache_or_control(self):
        evidence=Path(__file__).resolve().parents[1]/"evidence"
        rows=list(map(check.strict_json,(evidence/"serving/startup-host-a.jsonl").read_bytes().splitlines()))
        for edit in (lambda d:d[2]["offer"].update(route="worker"),
                     lambda d:d[2].update(correct=True),lambda d:d[76].update(initial=None),
                     lambda d:d[38]["integrity"]["rows"][2]["result"].update(completion_tokens=1),
                     lambda d:d[75].update(duration_s=1),lambda d:d[-1].update(verified_end=False)):
            data=copy.deepcopy(rows)
            edit(data)
            with self.assertRaises(ValueError):
                check.review(data)

    def test_direct_messages_sends_native_version_header(self):
        from reflow import client
        with patch("reflow.client.http.client.HTTPConnection") as conn:
            conn.return_value.getresponse.return_value.status=404
            with self.assertRaises(ValueError):
                list(client.post(1,"test","/anthropic/v1/messages",{}))
            self.assertEqual(conn.return_value.request.call_args.args[3]["Anthropic-Version"],"2023-06-01")
