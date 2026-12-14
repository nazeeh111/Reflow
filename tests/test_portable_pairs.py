"""Exercise the cold-first ordering, readback and preserved losses."""
from collections import Counter
import copy
import unittest

from research import portable_pairs as p


def example():
    seed=333
    tasks=list(p.draw(seed))
    items=[dict(configuration=p.SPEC,exclusions=p.identity(sorted(p.excluded(True))),
                inputs=dict(binary="1"*64,weights=p.p.MODEL,driver="2"*64,support="3"*64,cpp="4"*64)),
           dict(seed=seed,plan=p.identity(tasks))]
    for case,body in tasks:
        rows=[]
        for first in (True,False):
            n=1 if first and case["arm"]=="default" else 2
            call=dict(request=case["request"],elapsed_s=.8,status=200,chunks=2,closed=False,events=2)
            rows.append(dict(phase="first" if first else "repeat",call=call,elapsed_s=2 if first else 1,
                             text=p.identity(""),functions=[True]*n,ids=[p.identity(i) for i in range(n)],
                             arguments=case["expected"][:n]))
        items.append(dict(case=case,ready_s=1,rows=rows,wall_s=3.02,child_high_water=1<<30,wake_sum_ms=0.,
                          wake_ms=dict(n=60,min=0,p50=0,p95=0,p99=0,max=0)))
    return items+[dict(verified_end=True)]


class PortablePairs(unittest.TestCase):
    def test_order_match_coverage_and_no_promotion(self):
        for seed in (0,2**63-1):
            tasks=list(p.draw(seed))
            self.assertEqual(len(tasks),72)
            groups=Counter((q["name"],q["api"],q["arm"]) for q,_ in tasks[::2])
            self.assertEqual((len(groups),set(groups.values())),(12,{3}))
            self.assertEqual(len({(q["name"],tuple(q["expected"])) for q,_ in tasks}),36)
            for i in range(0,len(tasks),2):
                (a,x),(b,y)=tasks[i:i+2]
                self.assertEqual(x,y)
                self.assertNotEqual(a["arm"],b["arm"])
                self.assertNotIn((a["name"],tuple(a["expected"])),p.excluded(True))
                self.assertEqual(a["request"],p.identity(x))
        report=p.grade(example())
        self.assertEqual((report["offers"],report["questions"]),(144,36))
        self.assertTrue(report["eligible_for_opt_in_review"])
        self.assertFalse(report["default_change"] or report["service_speedup"] or report["gpu"])

    def test_credits_and_lost_work_require_valid_inputs(self):
        template=example()
        for fault in ("duplicate","wrong","type","arrival","gap","memory","attempt","negative","dropped"):
            rows=copy.deepcopy(template)
            trial=next(r for r in rows[2:-1] if r["case"]["arm"]=="plain")
            second=trial["rows"][1]
            if fault=="duplicate":
                second["ids"][0]=second["ids"][1]
            elif fault=="wrong":
                second["arguments"].reverse()
            elif fault=="type":
                second["functions"][0]=1
            elif fault=="arrival":
                trial["wall_s"]=96
                second["elapsed_s"]=93
                trial["wake_ms"]["n"]=1920
            elif fault=="gap":
                trial["wake_ms"]["n"]=2
            elif fault=="memory":
                rows[-2]["child_high_water"]=3<<30
            elif fault=="attempt":
                second["call"]["request"]="8"*64
            elif fault=="negative":
                second["call"]["elapsed_s"]=-5
            elif fault=="dropped":
                rows.pop(8)
            if fault in ("attempt","negative","dropped"):
                with self.assertRaises(ValueError,msg=fault):
                    p.grade(rows)
            else:
                self.assertFalse(p.grade(rows)["eligible_for_opt_in_review"],fault)
