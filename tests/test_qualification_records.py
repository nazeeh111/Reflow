"""Recalculate the two held-out Linux decisions from the original paired records."""
from hashlib import sha256
from pathlib import Path
import unittest

from reflow.client import strict_json
from research import hint_check, prefill
from tools import qualification


ROOT=Path(__file__).resolve().parents[1]/"evidence"


def read(path):
    return strict_json((ROOT/path).read_bytes())


class ReconciledTrials(unittest.TestCase):
    def paired(self,name,reader,revision,assigned):
        dispatch=read(f"qualification/{name}-dispatch.json")
        self.assertEqual(dispatch,dict(assignments=dict(zip("ab",assigned)),revision=revision))
        reconciliation=read(f"qualification/{name}-records.json")
        self.assertEqual(reconciliation["revision"],revision)
        self.assertRegex(reconciliation["source"],"^[0-9a-f]{40}$")
        self.assertNotEqual(reconciliation["source"],revision)
        proofs=reconciliation["receipts"]
        self.assertEqual(len(proofs),2)
        for key in ("job","id","run","sha256","digest"):
            self.assertNotEqual(proofs[0][key],proofs[1][key])
        records=read("runs.json")
        raw=[]
        datasets=[]
        results=[]
        for panel,proof in zip("ab",proofs,strict=True):
            path=f"serving/{name}-{panel}.jsonl"
            data=(ROOT/path).read_bytes()
            self.assertEqual(proof["assignments"],dispatch["assignments"])
            self.assertEqual((proof["revision"],proof["run"],proof["attempt"]),
                             (revision,dispatch["assignments"][panel],1))
            self.assertEqual(proof["file"],name+".jsonl")
            self.assertRegex(proof["digest"],"^sha256:[0-9a-f]{64}$")
            self.assertEqual(proof["sha256"],sha256(data).hexdigest())
            self.assertEqual(proof["records"],len(data.splitlines()))
            self.assertEqual({k:proof[k] for k in ("run","job","revision","outcome","records","sha256")}
                             |{"artifact":proof["file"]},records[path])
            qualification.bind_assignment(proof,data)
            rows=list(map(strict_json,data.splitlines()))
            result=reader.grade(rows)
            self.assertEqual(result,read(f"serving/{name}-{panel}-summary.json"))
            datasets.append(rows)
            raw.append(data)
            results.append(result)
        if name=="guidance":
            decision=reader.compare(datasets,read("qualification/guidance.json"),index=records,raw=raw,
                                    dispatch=dispatch,reconciled=reconciliation)
        else:
            decision=reader.compare(datasets,raw=raw,dispatch=dispatch,records=reconciliation)
        self.assertEqual(decision,read(f"qualification/{name}-decision.json"))
        return results,decision

    def test_guidance_keeps_the_original_two_dispatches(self):
        reports,decision=self.paired("guidance",hint_check,"891ca9226513ce97a8faf286902616a22c1c3d9d",
                                     (49397720823,49397739908))
        self.assertEqual(decision,dict(offers=1080,questions=108,eligible_for_installed_test=True,
                                       serving_gain=False,gpu_measured=False))
        for result,totals,digits in zip(reports,[(87,159,180),(93,129,180)],[(0,18,36),(0,9,36)]):
            self.assertTrue(result["valid"] and result["passed"])
            self.assertEqual(result["invalid_windows"],[])
            scores=result["scores"]
            keys=("base","repeat","separate")
            self.assertEqual(tuple(scores["all"][k]["credits"] for k in keys),totals)
            self.assertEqual(tuple(scores["digit_pairs"][k]["credits"] for k in keys),digits)
            self.assertEqual(scores["extra"]["separate"]["credits"],6)
            self.assertEqual(scores["transfer"]["separate"]["credits"],12)
            self.assertEqual(scores["guards"]["separate"]["credits"],18)
            for group in result["comparisons"].values():
                self.assertGreater(min(group["paired_95"][0],group["credit_97_5"][0]),0)
                self.assertEqual((group["lost"],group["lost_credit"],group["changed_errors"]),(0,0,0))
        self.assertEqual(reports[0]["reference"],reports[1]["reference"])

    def test_intermediate_step_keeps_displaced_tasks_in_the_denominator(self):
        reports,decision=self.paired("intermediate",prefill,"1f16f98cc89c8f0208bf13d29761e2cf5e771ceb",
                                     (49401876850,49401900676))
        self.assertEqual(decision,dict(planned=1152,reference_signatures=1,eligible_prefills=[],
                                       serving_gain=False,gpu_measured=False))
        phases=("cold","warm")
        rows=[r[p] for s in reports for r in s["metrics"].values() for p in phases]
        self.assertEqual([sum(r[k] for r in rows) for k in
                         ("arrivals","correct","credits","late","rejected","incomplete","timeout","eligible")],
                         [1152,1152,629,523,0,0,0,144])
        self.assertEqual(sum(r["server_queue_ms"]["n"] for r in rows),0)
        self.assertEqual(sum(r["progress"].get("no_sample",0) for r in rows),2)
        for mode,aggregate,families,change in [
                ("reflow",[64,109,144],[[48,14,2,0],[48,26,2,33],[48,44,5,47]],[(49,4,180),(4,39,180)]),
                ("unsampled",[65,102,145],[[48,17,0,0],[48,21,1,32],[48,45,4,48]],[(42,5,179),(2,45,183)])]:
            steps=[f"{mode}-{n}-c1-tauto" for n in (256,384,512)]
            self.assertEqual([sum(s["metrics"][k][p]["credits"] for s in reports for p in phases)
                              for k in steps],aggregate)
            for i,name in enumerate((steps[1],steps[2]+"-to-"+steps[1])):
                burst=[s["changes"][name][p] for s in reports for p in phases]
                self.assertEqual((sum(d["gained_credit"] for d in burst),sum(d["lost_credit"] for d in burst),
                                  sum(d["matched"]["output_hash"] for d in burst)),change[i])
                for field,want in (("before",families[i*2]),("after",families[1])):
                    self.assertEqual([sum(d["families"][k][field] for d in burst)
                                      for k in ("short","long","json","tools")],want)
        for n,matches,gain,loss in [(256,175,5,6),(384,182,20,13),(512,185,5,6)]:
            burst=[s["matched_workers"][str(n)][p] for s in reports for p in phases]
            self.assertEqual(sum(d["matched"]["output_hash"] for d in burst),matches)
            self.assertEqual(sum(d["gained_credit"] for d in burst),gain)
            self.assertEqual(sum(d["lost_credit"] for d in burst),loss)

    def test_json_deadlines_and_native_timings_in_the_report(self):
        from research.measure import distribution
        trials=[item["trial"] for side in "ab"
                for item in map(strict_json,(ROOT/f"serving/intermediate-{side}.jsonl").read_bytes().splitlines())
                if "trial" in item]
        note=(ROOT.parent/"docs/intermediate.md").read_text(encoding="utf-8")
        for engine,worker in [("unsampled","Stock"),("reflow","Reflow")]:
            for step in (256,384,512):
                rows=[v for t in trials if t["name"]==f"{engine}-{step}-c1-tauto"
                      for phase in t["phases"] for v in phase["rows"] if v["id"] in (1,5)]
                self.assertEqual(len(rows),48)
                self.assertTrue(all(r["budget_ms"]==12000 and
                                    0<r["first_ms"]<=r["e2e_ms"] and r["correct"] is True for r in rows))
                early=sum(r["first_ms"]>12000 for r in rows)
                late=sum(r["first_ms"]<=12000<r["e2e_ms"] for r in rows)
                timely=sum(r["e2e_ms"]<=12000 for r in rows)
                measurements=([r["timings"]["prompt_ms"] for r in rows],
                              [r["first_ms"] for r in rows],[r["e2e_ms"]-r["first_ms"] for r in rows],
                              [r["e2e_ms"] for r in rows])
                line=" | ".join(f'{distribution(v)["p50"]/1000:.3f}' for v in measurements)
                self.assertIn(f"| {worker} | {step} | {early} | {late} | {timely} | {line} |",note)
                if step==512:
                    self.assertEqual(early,0)
                    self.assertEqual(sum(r["id"]==5 and r["e2e_ms"]>12000 for r in rows),24)

    def test_offline_readers_reject_substituted_archive_metadata(self):
        import copy
        for name,reader in [("guidance",hint_check.verify_archives),("intermediate",prefill.verify_jobs)]:
            raw=[(ROOT/f"serving/{name}-{panel}.jsonl").read_bytes() for panel in "ab"]
            records=read(f"qualification/{name}-records.json")
            dispatch=read(f"qualification/{name}-dispatch.json")
            sets=[list(map(strict_json,data.splitlines())) for data in raw]
            reader(sets,raw,dispatch,records)
            for field,value in [("digest","sha256:"+"0"*64),("bytes",1),("id",1),("job",1)]:
                altered=copy.deepcopy(records)
                altered["receipts"][0][field]=value
                with self.assertRaisesRegex(ValueError,"archive receipts changed"):
                    reader(sets,raw,dispatch,altered)
            for field,value in [("source","5"*40),("review",12345678)]:
                with self.assertRaisesRegex(ValueError,"archive receipts changed"):
                    reader(sets,raw,dispatch,dict(records,**{field:value}))

    def test_matched_workers_by_family_and_phase(self):
        from research.prefill_families import recount
        data=read("qualification/intermediate-families.json")
        self.assertEqual(recount(ROOT),data)
        self.assertAlmostEqual(data["maximum_dispatch_delay_ms"],5.966155,places=5)
        self.assertFalse(data["serving_gain"])
        for n,expected in [("256",[(0,0),(3,6),(2,0),(0,0)]),
                           ("384",[(0,0),(10,5),(2,1),(8,7)]),
                           ("512",[(0,0),(3,4),(2,1),(0,1)])]:
            totals=data["totals"][n]
            for label,bounds in zip(("short","long","json","tools"),expected,strict=True):
                row=totals[label]
                self.assertEqual((row["gained"],row["lost"]),bounds)
                self.assertEqual((row["offers"],row["improved_correct"],row["lost_correct"]),(48,0,0))
                self.assertEqual(row["after"]-row["before"],row["gained"]-row["lost"])
