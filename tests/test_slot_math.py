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
