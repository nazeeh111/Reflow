"""Regenerate the six original Linux study conclusions, including incomplete launches."""
import copy
import json
from pathlib import Path
import unittest

from research import backlog_live as queue, hint_check as hints, prefill, sampling
from tools import public_trials


ROOT=Path(__file__).resolve().parents[1]/"evidence"


def retained(stem):
    return [sampling.read(ROOT/"serving"/f"{stem}-{i}.jsonl") for i in "ab"]


class LinuxTrials(unittest.TestCase):
    def test_every_export_matches_the_pinned_archive_and_job_index(self):
        original=json.loads((ROOT/"qualification/linux-dispatch.json").read_bytes())
        checked=json.loads((ROOT/"qualification/linux-records.json").read_bytes())
        self.assertEqual(len(checked["receipts"]),6)
        index=json.loads((ROOT/"runs.json").read_bytes())
        for job,proof in zip(original,checked["receipts"],strict=True):
            self.assertEqual(job,{k:proof[k] for k in job})
            path="serving/"+proof["name"]+".jsonl"
            data=(ROOT/path).read_bytes()
            self.assertEqual(public_trials.sha256(data).hexdigest(),proof["sha256"])
            self.assertEqual(len(data.splitlines()),proof["records"])
            self.assertEqual(proof["binaries"]["reflow/bin/reflow-engine"],sampling.REFLOW)
            self.assertEqual({k:proof[k] for k in ("run","job","revision","outcome","records","sha256")}
                             |{"artifact":proof["file"]},index[path])
            if proof["file"]=="wave.jsonl":
                self.assertEqual(proof["binaries"]["build/stock-magnitude-engine"],sampling.STOCK)

    def test_no_credit_for_either_startup_failure(self):
        sets=retained("wave")
        report=prefill.compare(sets)
        self.assertEqual(report["readiness_failures"],[0,1])
        self.assertEqual(report["unstarted_offers"],1152)
        self.assertEqual(report["eligible_prefills"],[])
        for k,rows in zip("ab",sets):
            result=prefill.grade(rows)
            self.assertEqual(result,json.loads((ROOT/f"serving/wave-{k}-summary.json").read_bytes()))
            self.assertEqual((result["completed"],result["credits"],result["admitted"]),(0,0,512))
            self.assertEqual((len(result["unstarted"]["controls"]),len(result["unstarted"]["launches"])),(6,36))
            self.assertIsNone(result["failed_preparation_s"])
            fake=copy.deepcopy(rows)
            fake[2]["seconds"]=1.
            with self.assertRaises(ValueError):
                prefill.grade(fake)
        with self.assertRaises(ValueError):
            prefill.compare([sets[0],sets[0]])

    def test_scheduler_replay_retains_offers_lost_credits_and_order_failures(self):
        sets=retained("backlog")
        reports=list(map(queue.grade,sets))
        for k,result in zip("ab",reports):
            self.assertEqual(result,json.loads((ROOT/f"serving/backlog-{k}-summary.json").read_bytes()))
        for result in reports:
            self.assertTrue(all(len(d["delta"])==6 and d["matched"]["output_hash"]==48
                       for g in result["effects"].values() for d in g.values()))
        order=("fifo","deadline","defer")
        phases=[s["metrics"][a][p] for s in reports for a in order for p in ("cold","warm")]
        self.assertEqual([r["credits"] for r in phases],[18,21,23,25,19,25,2,1,1,1,1,2])
        self.assertEqual([sum(r[k] for r in phases) for k in
                         ("arrivals","correct","late","rejected","incomplete","eligible")],[576,576,437,0,0,68])
        self.assertEqual(sum(not t["in_order"] for p in phases for t in p["schedules"]),4)
        self.assertEqual(reports[0]["effects"]["fifo_to_defer"]["warm"]["order_check"]["robust_gains"],4)
        self.assertEqual(reports[1]["effects"]["fifo_to_defer"]["cold"]["lost_credit"],1)
        for phase,effect,invalid_arm in (("cold",-1,"defer"),("warm",1,"fifo")):
            change=reports[1]["effects"]["fifo_to_defer"][phase]
            self.assertEqual(change["delta"],[0,0,0,0,0,effect])
            self.assertFalse(reports[1]["metrics"][invalid_arm][phase]["schedules"][5]["in_order"])
        self.assertFalse(queue.compare(sets)["eligible_for_review"])

    def test_two_jobs_cannot_pass_on_one_recovered_primary_question_each(self):
        h=json.loads((ROOT/"qualification/hint-check.json").read_bytes())
        sets=retained("hint-check")
        self.assertFalse(hints.compare(sets,h)["eligible_for_installed_test"])
        for k,rows in zip("ab",sets):
            report=hints.grade(rows)
            self.assertEqual(report,json.loads((ROOT/f"serving/hint-check-{k}-summary.json").read_bytes()))
            self.assertTrue(report["valid"])
            self.assertEqual(report["scores"]["all"]["separate"]["credits"],174)
            self.assertEqual(report["comparisons"]["repeat"]["credit_97_5"],[0.,1.])
            self.assertEqual(report["comparisons"]["base"]["lost"],0)
            self.assertFalse(report["passed"])
