"""Check the recorded prompt intervention without downloading an agent or a model."""
import hashlib
import json
import unittest

from research.code_tasks import review
from research.format_review import grade, ROOT


class FixedWorkerPrompts(unittest.TestCase):
    def test_replay_both_jobs_and_retain_unavailable_evidence(self):
        paths=[ROOT/f"format-{i}.jsonl" for i in (1,2)]
        panels=grade(paths)
        records=json.loads((ROOT.parent/"runs.json").read_bytes())
        seen=set()
        for index,(path,panel) in enumerate(zip(paths,panels,strict=True)):
            receipt=records["serving/"+path.name]
            self.assertEqual(receipt["outcome"],("failure","success")[index])
            self.assertEqual(receipt["sha256"],panel["sha256"])
            raw=path.read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),receipt["sha256"])
            rows=list(map(json.loads,raw.splitlines()))
            self.assertEqual(review(rows),json.loads((ROOT/f"{path.stem}-summary.json").read_bytes()))
            self.assertEqual(len(rows),27)
            for r in rows:
                if "code_draw" in r:
                    self.assertNotIn(r["input_sha256"],seen)
                    seen.add(r["input_sha256"])
                if "run" in r:
                    self.assertEqual(r["initial_cache"],r["final_cache"])
            for label,phase in panel["phases"].items():
                self.assertEqual(phase["first_before_examples"],dict(pairs=8,same=8))
                self.assertEqual(phase["first_wire"],dict(pairs=8,same=0))
                supported=index==1 or label=="warm"
                self.assertEqual(phase["comparison_available"],supported)
                self.assertEqual(phase["paired_95"],[0,0] if supported else None)
                for arm in ("plain","checked"):
                    result=phase[arm]
                    self.assertEqual([result[k] for k in ("arrivals","eligible","credits","rejected_calls")],
                                     [8,8,0,0])
                    attempts=[a for r in rows if r.get("run")==arm for a in r["rows"] if a["phase"]==label]
                    self.assertEqual(len(attempts),8)
                    self.assertEqual(result["task_s_p95"],max(r["elapsed"] for r in attempts))
                    self.assertEqual(result["peak_rss_max"],max(r["reading"]["rss"] for r in attempts))
                    self.assertEqual(result["wake_ms_max"],max(r["reading"]["host"]["p99"] for r in attempts))
        self.assertEqual(len(seen),16)
        with self.assertRaises(ValueError):
            grade([paths[0],paths[0]])

    def test_exact_match_is_late_and_other_embedded_answers_have_extra_lines(self):
        trials=[(t["run"],r) for i in (1,2)
                for t in map(json.loads,(ROOT/f"format-{i}.jsonl").read_bytes().splitlines())
                for r in t.get("rows",[])]
        self.assertEqual(len(trials),64)
        correct=[r for _,r in trials if r["correct"]]
        self.assertEqual(len(correct),1)
        self.assertEqual(correct[0]["budget"],90)
        self.assertEqual(round(correct[0]["elapsed"],2),217.44)
        self.assertEqual(correct[0]["credit"],0)
        self.assertEqual(sum(r["elapsed"]>r["budget"] for _,r in trials),32)
        self.assertEqual(sum(r["result"].get("exit")=="timeout" for _,r in trials),2)
        self.assertEqual(sum("error" in r["result"] for _,r in trials),1)
        found=[(a,r) for a,r in trials if r["result"].get("full_answer_present")]
        self.assertEqual(len(found),19)
        self.assertTrue(all(a=="checked" and r["result"]["operator_suffix"] for a,r in found))
        self.assertEqual(sum(not r["result"]["single_line"] for a,r in found),18)
        calls=[c for _,r in trials for c in r["calls"]]
        self.assertEqual(len(calls),304)
        self.assertTrue(all(c["status"]==200 for c in calls))
        self.assertEqual(sum(not c.get("outputs") for c in calls),3)
        self.assertEqual(sum("first_ms" not in c for c in calls),1)
