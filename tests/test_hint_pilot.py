import copy
from collections import Counter
import json
from pathlib import Path
import unittest

from reflow.server import validate
from research import hint_pilot as h
from tests.test_release import records


def fixture(session):
    cfg=dict(h.SPEC,cpu="synthetic",logical=4,revision="d"*40)
    data=[dict(configuration=cfg,id=h.identity(cfg)),dict(ready_s=1,session_hash=h.identity(session)),
          dict(integrity=records()["qwen35-08b/magnitude"]["integrity"])]
    for i,(task,_) in enumerate(h.jobs()):
        ns=task["expected"]
        if len(ns)==2 and task["variant"] in ("base","repeat"):
            ns=ns[:1]
        calls=[dict(n=n,id_hash=h.identity([n,i]),right_function=True) for n in ns]
        data.append(dict(offer=dict(task,calls=calls,elapsed_s=1.0,http_status=200,queue_ms=1,error=None)))
    data.append(dict(window_s=195,host=dict(n=3820,min=0,p50=1,p95=3,p99=6,max=8),stable=True,
                     peak_rss=1<<30,rss_complete=True,rss_samples=3890,max_rss_gap_s=.09,sampler_error=None))
    return data+[dict(verified_end=True,elapsed_s=200)]


class Pilot(unittest.TestCase):
    def test_cases_all_derived_from_prior_questions_and_balanced(self):
        cases=list(h.jobs())
        self.assertEqual(len(cases),192)
        self.assertEqual(len({r["request_id"] for r,_ in cases}),192)
        history=list(h.development())
        for i,(task,b) in enumerate(cases):
            self.assertEqual(task["request_id"],h.identity(b))
            validate(json.dumps(b).encode(),h.MODEL,responses=task["api"]=="responses")
            source,body=history[i//4]
            self.assertEqual((task["function"],task["expected"]),(source["function"],source["expected"]))
            copy_b=copy.deepcopy(b)
            if task["variant"]!="base":
                if task["api"]=="chat":
                    hint=copy_b["messages"].pop(0)["content"]
                else:
                    hint=copy_b.pop("instructions" if task["api"]=="responses" else "system")
                self.assertEqual(hint,h.HINTS[task["variant"]])
            if "cache_salt" in body:
                copy_b["cache_salt"]=body["cache_salt"]
            self.assertEqual(copy_b,body)
        for k in range(4):
            self.assertEqual(Counter(task["variant"] for task,_ in cases[k::4]),dict.fromkeys(h.HINTS,12))

    def test_selection_cannot_deploy_or_erase_a_miss(self):
        first,second=fixture(1),fixture(2)
        expected=min(("separate","count"),key=lambda name:len(h.HINTS[name]))
        self.assertEqual(h.select([first,second]),dict(candidate=expected,planned=384,serving_gain=False,deploy=False))
        with self.assertRaises(ValueError):
            h.select([first,first])
        altered=copy.deepcopy(second)
        for variant in ("separate","count"):
            next(t["offer"] for t in altered if t.get("offer",{}).get("variant")==variant
                 and len(t["offer"]["expected"])==1)["calls"].clear()
        self.assertIsNone(h.select([first,altered])["candidate"])
        for change in (lambda d:d[-2].update(peak_rss=5<<30),lambda d:d[-2]["host"].update(n=15),
                       lambda d:d[4]["offer"].update(error="OSError",http_status=429,calls=[])):
            data=copy.deepcopy(second)
            change(data)
            self.assertIsNone(h.select([first,data])["candidate"])
        second[5]["offer"]["request_id"]="c"*64
        with self.assertRaises(ValueError):
            h.grade(second)

    def test_omission_differs_only_from_repeat(self):
        data=fixture(1)
        for item in data:
            r=item.get("offer")
            if r and len(r["expected"])==3:
                r["calls"]=r["calls"][:1 if r["variant"]=="repeat" else 2]
        self.assertIsNone(h.select([data,fixture(2)])["candidate"])
