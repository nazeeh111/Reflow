"""Control the shapes, independent processes, numerical identities and position checks."""
import copy
from hashlib import sha256
import unittest

from research import slot_math as m


def sample(slot):
    return dict(slot=slot,token=12,logit=1.25,eog=False,piece="b"*64,fingerprint="abc")


def fixture():
    link=m.strict_json(m.LINK.read_bytes())
    link["cpp"]=sha256(m.source()).hexdigest()
    link["binary"]="3"*64
    rows=[dict(configuration=m.SPEC,link=link,driver=m.file_hash(m.__file__),
               forecast=dict(workload=vars(m.live.WORK),fit="likely",ram_needed=2<<30,ram_available=5<<30))]
    for n,arm in m.plan():
        steps=[]
        for cmd,expected in m.commands(arm):
            if cmd.startswith("step "):
                steps.append(dict(tokens=expected["tokens"],process_ms=50,rss_bytes=4096,
                                  results=[sample(slot) for slot,_ in expected["outputs"]]))
            elif "positions" in expected:
                steps.append(dict(expected,rss=[2048,1024]))
            else:
                steps.append(expected)
        rows.append(dict(round=n,arm=arm,steps=steps,ready_s=1,wall_s=5,peak_child=4096))
    return rows+[dict(stable=True)]


class SameContext(unittest.TestCase):
    def test_exact_schedule_and_no_physical_credit(self):
        rows=fixture()
        report=m.grade(rows)
        self.assertEqual(report["processes"],18)
        self.assertTrue(report["all_match"])
        self.assertEqual([t["removed"] for t in report["cancellations"]],[7,2]*3)
        self.assertEqual(report["credited_free_bytes"],0)
        self.assertFalse(report["change_default"] or report["serving_gain"] or report["gpu_measured"])
        for r in report["checks"]:
            self.assertEqual(sum(s["samples"] for s in r["fresh"].values()),11)
            self.assertEqual(sum(s["same_records"] for s in r["matched_shape"].values()),11)
        self.assertEqual([x[1] for x in list(m.plan())[6:12]],list(m.ORDER)[::-1])
        self.assertEqual([s["tokens"] for s in rows[1]["steps"] if "tokens" in s],
                         [12,2,1,6,1,3,1,2,6,1])
        self.assertEqual(rows[1]["steps"][4]["positions"],[0,7])
        self.assertEqual(rows[2]["steps"][4]["positions"],[7,7])
        self.assertIn(b"server.get_llama_context()",m.source())
        self.assertIn(b"llama_n_ctx_seq(ctx) == max_context",m.source())
        self.assertNotIn(b"@probe-",m.source())

    def test_separate_greedy_and_numerical_differences(self):
        data=fixture()
        data[1]["steps"][5]["results"][0]["fingerprint"]="12"
        report=m.grade(data)
        self.assertFalse(report["all_match"])
        item=report["checks"][0]["matched_shape"]["survivor"]
        self.assertEqual((item["same_tokens"],item["same_records"]),(3,2))
        self.assertEqual(report["checks"][1]["repeat"]["survivor"]["same_records"],2)
        changes=fixture()
        changes[6]["steps"][2]["results"][0]["token"]+=1
        report=m.grade(changes)
        self.assertEqual(report["checks"][0]["fresh_split"]["reused"]["same_tokens"],1)
        self.assertEqual(report["checks"][0]["fresh"]["reused"]["same_tokens"],2)
        self.assertFalse(report["all_match"])

    def test_fail_closed_on_incomplete_or_corrupt_observation(self):
        data=fixture()
        for idx,update in ((4,dict(positions=[1,7])),(4,dict(positions=[0,0])),(4,dict(retained=1)),
                           (5,dict(results=[])),(2,dict(tokens=6)),(5,dict(rss_bytes=0)),
                           (7,dict(hit=1)),(16,dict(results=[sample(0)])),(18,dict(hit=2))):
            r=copy.deepcopy(data)
            r[1]["steps"][idx].update(update)
            with self.subTest(idx=idx,update=update), self.assertRaises(ValueError):
                m.grade(r)
        for mutate in (lambda d:d[-1].update(stable=False),lambda d:d[0]["link"]["archives"].clear(),
                       lambda d:d[0].update(driver="b"*64),lambda d:d.pop(5),
                       lambda d:d[1]["steps"][5]["results"][0].update(logit=float("nan")),
                       lambda d:d[1].update(round=1)):
            r=copy.deepcopy(data)
            mutate(r)
            with self.assertRaises(ValueError):
                m.grade(r)

    def test_apple_archive_and_sequence_occupancy(self):
        import json
        from tools.report import SENSITIVE
        folder=m.LINK.parent
        ledger=folder/"slot-math.jsonl"
        summary=folder/"slot-math-summary.json"
        self.assertEqual(m.file_hash(ledger),"7b379a20984d3886ec345e690ec198ab97191bcecb29161ec0306437292c19d9")
        self.assertEqual(m.file_hash(summary),"2a58bef64bb63447a9d7d4c9c5bcfb348a234d15935bd49bdc0de41bb67424a2")
        rows=list(map(m.strict_json,ledger.read_bytes().splitlines()))
        report=m.grade(rows)
        self.assertEqual(report,m.strict_json(summary.read_bytes()))
        # Only integer vocabulary IDs may use the field named token.
        public=copy.deepcopy(rows)
        for record in public[1:-1]:
            for operation in record["steps"]:
                for prediction in operation.get("results",[]):
                    number=prediction.pop("token")
                    self.assertIs(type(number),int)
                    self.assertTrue(0<=number<2**31)
                    prediction["vocabulary_id"]=number
        self.assertIsNone(SENSITIVE.search(json.dumps(public,allow_nan=False)))
        self.assertEqual(report["processes"],18)
        self.assertFalse(report["all_match"] or report["change_default"] or report["serving_gain"])
        self.assertEqual(report["credited_free_bytes"],0)
        def covers_work(row):
            work=[s["process_ms"] for s in row["steps"] if "process_ms" in s]
            # Native output prints the first interval at default precision.
            return row["ready_s"]+(sum(work)-len(work))/1000 <= row["wall_s"]
        self.assertTrue(all(covers_work(r) for r in rows[1:-1]))
        self.assertFalse(covers_work(dict(rows[1],wall_s=89)))
        prior=m.strict_json((folder/"default.jsonl").read_bytes().splitlines()[1])["checks"]
        lookup={s["token"]:s["bytes"] for pair in prior.values() for group in pair for s in group}
        pieces=[s for r in rows[1:-1] for step in r["steps"] for s in step.get("results",[])]
        self.assertEqual(len(pieces),93)
        for prediction in pieces:
            self.assertEqual(prediction["piece"],m.identity(lookup[prediction["token"]]))
        groups={(d["round"],d["arm"]):d for d in rows[1:-1]}
        def predictions(rnd,arm):
            return [p for call in groups[rnd,arm]["steps"] for p in call.get("results",[])]
        for i in range(3):
            for arm,expected in [("cancel",[[0,7],[0,8],[7,8],[7,8],[0,8],[7,8]]),
                                 ("finish",[[7,7],[7,8],[7,8],[7,8],[2,8],[7,8]])]:
                trace=groups[i,arm]["steps"]
                self.assertEqual([s["positions"] for s in trace if "positions" in s],expected)
                self.assertEqual([s["hit"] for s in trace if "hit" in s],[0,0,0,3,0,0])
                self.assertEqual([s["tokens"] for s in trace if "tokens" in s],[12,2,1,6,1,3,1,2,6,1])
            actual=predictions(i,"cancel")
            normal=predictions(i,"finish")
            self.assertEqual(actual,normal)
            x,y,z,split=[predictions(i,k) for k in ("x","y","z","split")]
            self.assertEqual(len(actual),11)
            self.assertEqual(actual[:4],normal[:4])
            self.assertEqual(actual[4:],normal[4:])
            self.assertEqual([a["token"] for a in z],[b["token"] for b in split])
            for a,b in zip(z,split,strict=True):
                self.assertNotEqual(a["logit"],b["logit"])
                self.assertNotEqual(a["fingerprint"],b["fingerprint"])
            expected=[x[0],y[0],x[1],y[1],y[2],*x,*z,*z]
            self.assertEqual([p["token"] for p in actual],[p["token"] for p in expected])
            for idx,seq in enumerate((actual,expected)):
                grouping={"interrupted":[seq[0],seq[2]],"survivor":[seq[1],seq[3],seq[4]],
                          "replay":seq[5:7],"reused":seq[7:9],"prefill":seq[9:]}
                for name,records in grouping.items():
                    for item,original in zip(records,prior[name][idx],strict=True):
                        obs=dict(original)
                        obs["piece"]=m.identity(obs.pop("bytes"))
                        self.assertEqual(obs,item)
            self.assertEqual([j for j,(a,b) in enumerate(zip(actual,expected,strict=True)) if a==b],
                             [5,6,9,10])
            self.assertEqual([p["token"] for p in actual[7:9]],[p["token"] for p in split])
            self.assertTrue(all(a["fingerprint"]!=b["fingerprint"]
                                for a,b in zip(actual[7:9],split,strict=True)))
