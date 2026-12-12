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
