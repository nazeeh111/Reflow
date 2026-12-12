import unittest
from unittest.mock import patch

from research.build_control import PROVIDER, without_exporter
from research.provider import (SCHEDULE, BUDGET, ENGINE_SHA, WEIGHTS, MEMORY, MAX_DELAY, MAX_SAMPLE_GAP,
                               analyze, job, wire, observe)
from research.measure import identity


class ExporterControl(unittest.TestCase):
    def test_one_line_only(self):
        self.assertEqual(without_exporter(b"before\n"+PROVIDER+b"after\n"),b"before\nafter\n")
        for invalid in (b"unknown",PROVIDER*2):
            with self.assertRaises(ValueError):
                without_exporter(invalid)

    def test_deadlines_fixed_and_unavailable_rows_not_dropped(self):
        build = dict(commit=ENGINE_SHA,binaries=["a","b","c"],
                     original="f0317b7e8b85451bf527fe949dd1244202e726e39b95a9b536eecbd657025c07",
                     modified="95d851bf7e277f2b5a467748716fcd633fcad848643a51c9be672a0c3317444e")
        cfg = dict(build=build, weights=WEIGHTS, slots=1,context=32768,tuning=2,prefill=256,
                   budgets=BUDGET, rss=MEMORY,host_ms=MAX_DELAY,max_gap=MAX_SAMPLE_GAP,host="fixture")
        state = dict(count=1,bytes=1)
        records = [dict(id=identity(cfg),configuration=cfg), dict(calibrated=state,seconds=1)]
        for i,order in enumerate(SCHEDULE):
            task = job(i,i)
            records.append(dict(seed=i,task=task))
            for name in order:
                rows=[dict(phase=p,budget=d,elapsed=None,wire=wire(task["body"]),status="unavailable",
                           eligible=False,correct=False,credit=0) for p,d in BUDGET.items()]
                records.append(dict(index=i,arm=name,start_cache=state,rows=rows))
        records.append(dict(verified_end=True))
        result=analyze(records)
        self.assertEqual(sum(v["failures"] for v in result["metrics"].values()),72)
        self.assertTrue(all(v["saved_first_ms"]["paired_95"] is None for v in result["comparisons"].values()))
        self.assertFalse(result["promotion"])
        records[3]["rows"][0]["wire"]="altered"
        with self.assertRaises(ValueError):
            analyze(records)

    def test_raw_response_failure_and_missing_delta_are_never_timed_as_zero(self):
        with patch("research.provider.post",side_effect=ValueError("local server returned 429")):
            outcome=observe(1234,"unused",job(0,221))
        self.assertEqual(outcome["status"],"rejected")
        self.assertFalse(outcome["correct"])
        self.assertIsNone(outcome["first_ms"])
