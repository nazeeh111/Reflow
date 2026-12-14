"""Exercise the cold-first ordering, readback and preserved losses."""
from collections import Counter
import copy
import unittest
from pathlib import Path

from research import portable_pairs as p


ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"evidence/mac/native"


def guard():
    return list(map(p.strict_json,(DATA/"suite-plain.jsonl").read_bytes().splitlines()))


def example():
    seed=333
    tasks=list(p.draw(seed))
    inputs=guard()[0]["inputs"]
    items=[dict(configuration=p.SPEC,exclusions=p.identity(sorted(p.excluded(True))),
                inputs=dict(binary=inputs["binary"],weights=p.p.MODEL,driver="2"*64,support=inputs["driver"],cpp=inputs["source"])),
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
        self.assertFalse(p.grade(example())["eligible_for_opt_in_review"])
        report=p.grade(example(),mixed=guard())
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
                self.assertFalse(p.grade(rows,mixed=guard())["eligible_for_opt_in_review"],fault)

    def test_held_out_native_replay_retains_lost_first_answer_and_late_credit(self):
        root=ROOT
        data=root/"evidence/mac/native"
        ledger=data/"pairs.jsonl"
        self.assertEqual(p.file_hash(ledger),"1739f7ad57c59116a6f18f1c9c0e6a22761b86e1d06a9ea0de7579ec37c86ff6")
        rows=list(map(p.strict_json,ledger.read_bytes().splitlines()))
        inputs=rows[0]["inputs"]
        self.assertEqual(inputs["binary"],p.strict_json((data/"route-link.json").read_bytes())["binary"])
        # Collection predates the failure-recording change. Pin the actual original.
        self.assertEqual(inputs["driver"],"b7c5f67a45ed37de9d5b40a9710eb83ce382d9628fc78f3a3b75c929619a9402")
        for key,file in [("cpp","portable_routes.cpp"),("support","portable_routes.py")]:
            self.assertEqual(inputs[key],p.file_hash(root/"research"/file))
        report=p.grade(rows,mixed=guard())
        self.assertEqual(report,p.strict_json((data/"pairs-summary.json").read_bytes()))
        self.assertFalse(report["eligible_for_opt_in_review"])
        self.assertEqual(report["peak_child"],1780318208)
        self.assertEqual([r["lost_correct"] for r in report["panels"]],[0,1])
        self.assertEqual([r["lost_credit"] for r in report["panels"]],[0,1])
        for panel in report["panels"]:
            self.assertLessEqual(max(panel["paired_95"][0],panel["paired_97_5"][0]),0)
        for setting,expected in [("default",(64,63,1,8)),("plain",(71,71,0,1))]:
            scores=[r["scores"][setting] for r in report["panels"]]
            self.assertEqual(tuple(sum(v["all"][k] for v in scores)
                                   for k in ("correct","credited","late","first_only")),expected)
            self.assertEqual(sum(v["find_item"]["correct"] for v in scores),36)
            self.assertEqual(sum(v["all"]["invalid"]+v["all"]["incomplete"] for v in scores),0)
        case={i["case"]["arm"]:[r["arguments"] for r in i["rows"]] for i in rows[2:-1]
              if i["case"]["api"]=="responses" and i["case"]["expected"]==[19,77]}
        self.assertEqual(case,{"default":[[19,77],[19]],"plain":[[19],[19,77]]})

    def test_repeat_eof_and_timeout_on_shutdown_preserve_completed_answers(self):
        from contextlib import contextmanager
        from subprocess import TimeoutExpired
        from unittest.mock import patch, Mock
        import sys
        for problem,completed,attempted in (("launch",0,0),("first",0,1),("repeat",1,2),("shutdown",2,2)):
            rows=[]
            case,body=next(p.draw(42))
            class Stream:
                def __init__(self):
                    self.calls=[]
                def request(self,api,query):
                    index=len(self.calls)
                    self.calls.append(dict(request=p.identity(query),elapsed_s=.1,events=3,chunks=3,
                                           status=200,closed=False))
                    if problem==("first","repeat")[index]:
                        raise EOFError("private details")
                    yield dict(text="",calls=[dict(name=case["name"],arguments={"n":n},id=str(j))
                                              for j,n in enumerate(case["expected"])])
            @contextmanager
            def handlers(*args,**kwargs):
                if problem=="launch":
                    raise OSError("private location")
                yield Stream(),.1
                if problem=="shutdown":
                    raise TimeoutExpired("private command",45)
            with (patch.dict(sys.modules,resource=Mock()),patch.object(p.p,"handlers",handlers),
                  patch.object(p,"decode",side_effect=lambda events,api:next(events)),
                  self.assertRaises((EOFError,OSError,TimeoutExpired))):
                p.serve_pair(None,None,None,{},case,body,rows.append,0)
            self.assertEqual(len(rows),1)
            result=rows[0]
            self.assertEqual((result["phase"],result["attempted"],result["unattempted"]),
                             (problem,attempted,144-attempted))
            self.assertEqual(result["exception"],{"launch":"OSError","shutdown":"TimeoutExpired"}.get(problem,"EOFError"))
            self.assertEqual(len(result["rows"]),completed)
            self.assertTrue(all(p.correct(case,r) and r["elapsed_s"]>0 for r in result["rows"]))
            self.assertTrue(result["wall_s"]>=result["failure_elapsed_s"]>=0)
            self.assertNotIn("private",repr(result))

    def test_mixed_check_must_pass_on_the_same_alternate_worker(self):
        rows=example()
        for issue in ("worker","request","mode","incorrect","closed","changed","omitted","memory","wake"):
            suite=guard()
            cancel=next(r for r in suite if r.get("mode")=="cancel")
            if issue=="worker":
                suite[0]["inputs"]["binary"]="f"*64
            elif issue=="request":
                cancel["calls"][0]["request"]="a"*64
            elif issue=="mode":
                suite[0]["setting"]="default"
            elif issue=="incorrect":
                suite[2]["passed"]=False
            elif issue=="closed":
                cancel["calls"][1]["closed"]=False
            elif issue=="changed":
                cancel["after"]="e"*64
            elif issue=="omitted":
                suite.pop(20)
            elif issue=="memory":
                suite[-1]["process_peak_rss"]=3<<30
            elif issue=="wake":
                suite[-1]["host_wake_ms"]["p99"]=60
            if issue in ("worker","request","mode","omitted"):
                with self.assertRaises(ValueError,msg=issue):
                    p.grade(rows,mixed=suite)
            else:
                self.assertFalse(p.grade(rows,mixed=suite)["eligible_for_opt_in_review"],issue)
