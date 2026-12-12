import unittest

from tools.product import account


class ProductAccounting(unittest.TestCase):
    def test_delays_and_rejected_work(self):
        before = dict(session="a", counters=dict(rejected=1,cancelled=0))
        after = dict(session="a", counters=dict(rejected=2,cancelled=0))
        phase = dict(rejected=1, rows=[dict(status="complete",server_queue_ms=200,e2e_ms=230),
                                      dict(status="rejected",server_queue_ms=None,e2e_ms=4)])
        result = account(phase, before, after)
        self.assertEqual(result["admitted_queue_ms"]["p95"],200)
        self.assertEqual(result["rejected_e2e_ms"]["p95"],4)
        for end in (dict(after,session="b"),before):
            with self.assertRaises(ValueError):
                account(phase, before, end)
        for invalid in (None,300,-1):
            phase["rows"][0]["server_queue_ms"] = invalid
            with self.assertRaises(ValueError):
                account(phase, before, after)

    def test_all_timeouts_and_rejections_preserve_following_phases(self):
        import json
        from pathlib import Path
        from research.application import product
        from research.measure import distribution
        path = Path(__file__).resolve().parents[1]/"evidence/serving/admission-reuse.jsonl"
        records = list(map(json.loads,path.read_bytes().splitlines()))
        base = product(records)
        before = dict(session="s",counters=dict(cancelled=0,rejected=0))
        original_credit = {run["phase"]:run["credited"] for run in records[3:5]}
        for run, label in zip(records[3:5], ("TimeoutError","rejected")):
            rejected = 8 if label == "rejected" else 0
            rows = [dict(id=x["id"],budget_ms=x["budget_ms"],target_ms=x["target_ms"],
                         status=label,correct=False,server_queue_ms=None,first_ms=None,
                         stream_gaps_ms=[],e2e_ms=30010.0) for x in run["rows"]]
            run.update(rows=rows,failed=8,rejected=rejected,late=8,correct=0,on_time=0,
                       credited=0,goodput_s=0,completed_s=0,output_tokens_s=None)
            after = dict(session="s",counters=dict(rejected=rejected,cancelled=8-rejected))
            run.update(account(run,before,after))
            self.assertEqual(run["admitted_queue_ms"],distribution([]))
        report = product(records)
        for phase in ("cold","warm"):
            observed = report["settings"]["fifo-8"][phase]
            self.assertEqual(observed["arrivals"],80)
            self.assertEqual(observed["failed"]+observed["correct"],80)
            self.assertEqual(observed["credited"],base["settings"]["fifo-8"][phase]["credited"]
                             -original_credit[phase])
            self.assertEqual(report["settings"]["deadline-8"][phase],base["settings"]["deadline-8"][phase])
