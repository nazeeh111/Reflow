"""Recount the published simulation independently of its scheduler and grader."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from statistics import mean
import unittest

HERE=Path(__file__).resolve().parents[1]/"evidence/simulation"


class PublishedSimulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipt=json.loads((HERE/"receipt.json").read_bytes())
        cls.report=json.loads((HERE/"summary.json").read_bytes())
        cls.records=list(map(json.loads,(HERE/"replays.jsonl").read_bytes().splitlines()))

    def test_receipt_identities_and_completeness(self):
        cfg=self.records[0]["frozen"]
        self.assertEqual(self.records[0]["sha256"],self.receipt["frozen"])
        self.assertEqual(cfg["revision"],self.receipt["revision"])
        for file,field in (("replays.jsonl","sha256"),("summary.json","summary")):
            self.assertEqual(hashlib.sha256((HERE/file).read_bytes()).hexdigest(),self.receipt[field])
        self.assertEqual(self.report["ledger"],self.receipt["sha256"])
        self.assertTrue(self.report["simulated"])
        self.assertIsNone(self.report["measured_payback"])
        self.assertFalse(self.report["hardware_measurement"] or self.report["promotion"])
        self.assertEqual(len(self.records),1634)
        self.assertEqual(self.records[-1],dict(end="simulation-only-v1",frozen=self.receipt["frozen"]))
        traces=[r for r in self.records if "seed" in r]
        self.assertEqual([r["seed"] for r in traces],self.receipt["seeds"])
        self.assertEqual(len({r["workload"] for r in traces}),32)
        self.assertEqual(len({r["seed"] for r in traces}) ,32)
        for idx,r in enumerate(traces):
            self.assertEqual(traces[idx^1]["seed"],r["warm_seed"])
            self.assertEqual((r["panel"],r["trial"],r["direction"]),(idx//16,idx//2%8,idx%2))
            self.assertNotIn(r["seed"],cfg["training"])
            self.assertEqual((len(r["requests"]),sum(t["cancel"] is not None for t in r["requests"])),(32,1))

    def test_count_all_outcomes_check_limits_and_reproduce_pairs(self):
        cfg=self.records[0]["frozen"]
        draws={r["seed"]:r["requests"] for r in self.records if "seed" in r}
        cost={c["name"]:c for c in cfg["scenarios"]}
        sums=defaultdict(Counter)
        wins=defaultdict(list)
        counts=0
        for r in self.records[1:-1]:
            if "seed" in r:
                draw=r
                continue
            case,method=r["case"],r["policy"]
            ref=self.report["cases"][case]
            key=ref["settings"].get(method,cfg["probes"].get(method))
            self.assertEqual(key,r["setting"])
            for label in ("cold","warm"):
                stream=draws[draw["seed" if label=="cold" else "warm_seed"]]
                obs=r[label]
                self.assertLessEqual(obs["peak"]+64*1024**2,cost[case]["room"])
                self.assertLessEqual(obs["poll_max"],50_000)
                self.assertLessEqual(obs["committed"],obs["peak"])
                self.assertIn(obs["returned"],(0,336*1024**2))
                if case=="pinned":
                    self.assertEqual(obs["returned"],0)
                if case=="slow_capture":
                    self.assertEqual((obs["capture_us"],obs["replay"]),(0,0))
                group=case,method,label
                tally=sums[group]
                tally.update({k:obs[k] for k in ("capture_us","release_us","returned","elapsed","prime_us")})
                for i,row in enumerate(obs["rows"]):
                    counts+=1
                    task=stream[i^7 if case=="reverse_ties" else i]
                    terminal,queue,first,duration,hits,tokens=row
                    self.assertLessEqual(queue,duration)
                    self.assertLess(hits,task["prompt"])
                    self.assertEqual(hits%16,0)
                    if task["cancel"] is not None:
                        self.assertEqual(terminal,"cancelled")
                        self.assertGreaterEqual(task["at"]+duration,task["cancel"])
                        tally["cancel_checks"]+=1
                        continue
                    tally["offered"]+=1
                    if terminal=="complete":
                        self.assertLess(queue,first)
                        self.assertEqual(tokens,task["output"])
                        tally["tokens"]+=tokens
                        tally["valid" if task["valid"] else "invalid"]+=1
                        tally["late"]+=int(duration>task["budget"])
                    else:
                        self.assertIn(terminal,("rejected","capacity"))
                        self.assertEqual((first,tokens),(None,0))
                        tally["rejected"]+=1
                    yes=terminal=="complete" and task["valid"] and duration<=task["budget"]
                    wins[group].append(yes)
                    tally["credit"]+=yes
        self.assertEqual(counts,102400)
        self.assertEqual(len(sums),100)
        for (case,method,label),tally in sums.items():
            expected=self.report["cases"][case]["phases"][label][method]
            self.assertEqual((tally["offered"],tally["cancel_checks"]),(992,32))
            self.assertEqual(tally["offered"],tally["rejected"]+tally["valid"]+tally["invalid"])
            for name,value in tally.items():
                self.assertEqual(value,expected.get(name,0),(case,method,label,name))
        for case,rec in self.report["cases"].items():
            for label,comparisons in rec["compared"].items():
                for name,data in comparisons.items():
                    start,end=name.split("_to_")
                    a,b=wins[case,start,label],wins[case,end,label]
                    self.assertEqual(data["gained"],sum(y and not x for x,y in zip(a,b)))
                    self.assertEqual(data["lost"],sum(x and not y for x,y in zip(a,b)))
                    deltas=[(sum(b[i:i+62])-sum(a[i:i+62]))/2 for i in range(0,992,62)]
                    self.assertEqual([v for t in data["panels"] for v in t["delta"]],deltas)
                    self.assertEqual(data["mean"],mean(deltas))
        for case in ("tight","pinned"):
            s=sums[case,"large_adaptive","warm"]
            self.assertGreater(s["release_us"],0)
            self.assertEqual(sums[case,"small_adaptive","warm"]["release_us"],0)
            self.assertEqual(s["returned"],s["release_us"]//4000*336*1024**2 if case=="tight" else 0)

    def test_table_precision_and_post_review_payback_are_reproducible(self):
        import math
        ref=self.report["cases"]["reference"]
        self.assertEqual(ref["best_simple"],"graphs")
        self.assertIsNone(ref["simulated_tuning_payback_pairs"])
        self.assertTrue(all(s["simulated_tuning_payback_pairs"] is None
                            for s in self.report["cases"].values()))
        expected=[101.4,278.8,265.6,318.4,366.7,408.7,400.2]
        article=(HERE.parents[1]/"docs/simulation.md").read_text()
        for family,rate in zip(self.records[0]["frozen"]["families"],expected,strict=True):
            runs=[v["warm"] for v in self.records
                  if v.get("case")=="reference" and v["policy"]==family]
            total=sum(row[5] for v in runs for row in v["rows"] if row[0]=="complete")
            seconds=sum(v["elapsed"] for v in runs)/1e6
            self.assertEqual(round(total/seconds,1),rate)
            self.assertIn(f"| {rate:.1f} |",article)
        for phase in ("cold","warm"):
            diff=ref["compared"][phase]["graphs_to_fixed_joint"]
            self.assertTrue(all(p["paired_95"][0]>0 for p in diff["panels"]))
            self.assertEqual(diff["lost_valid"],0)
        saving=sum((1 if v["policy"]=="graphs" else -1)*(v["cold"]["elapsed"]+v["warm"]["elapsed"])
                   for v in self.records if v.get("case")=="reference"
                   and v["policy"] in ("graphs","fixed_joint"))
        self.assertEqual(saving,18_696_085)
        self.assertEqual(math.ceil(ref["tuning_us"]*len(self.receipt["seeds"])/saving),2938)
        self.assertIn("2,938 cold and warm runs",article)
