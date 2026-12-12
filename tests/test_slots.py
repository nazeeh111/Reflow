import unittest

from research.slots import ORDER, ROUNDS, ordering, workload
from research.paired import jobs
from research.codex_pairs import MODEL


class SlotComparison(unittest.TestCase):
    def test_counters_and_scheduled_requests(self):
        for setting in ORDER:
            self.assertEqual(sum(ordering(i)[0] == setting for i in range(ROUNDS))
                             +sum(ordering(i)[-1] == setting for i in range(ROUNDS)),
                             ROUNDS if setting[0]==2 else 0)
        for i in range(0, ROUNDS, 2):
            self.assertEqual(ordering(i), ordering(i+1)[::-1])
        for x, y, z in zip(workload(417, True), workload(417, False), jobs(417, MODEL)):
            self.assertTrue(x["body"].pop("cache_prompt"))
            self.assertFalse(y["body"].pop("cache_prompt"))
            self.assertEqual(x,y)
            self.assertEqual(x["at_ms"],z["at_ms"])
            self.assertEqual(x["budget_ms"],z["budget_ms"])
            self.assertGreater(x["socket_timeout_s"]*1000, x["budget_ms"])
            self.assertNotEqual(x["body"]["messages"], z["body"]["messages"])

    def test_initial_slot_results_and_four_way_order(self):
        from pathlib import Path
        import json
        from research.slots import comparison
        schedules = [ordering(i,4) for i in range(ROUNDS)]
        for mode in (True,False):
            starts = [[p for p,flag in schedule if flag == mode][0] for schedule in schedules]
            self.assertEqual(starts.count(4),ROUNDS//2)
            self.assertEqual(starts.count(2),ROUNDS//2)
        root = Path(__file__).resolve().parents[1] / "evidence/serving"
        records = list(map(json.loads,(root/"slots.jsonl").read_bytes().splitlines()))
        result = comparison(records)
        self.assertEqual(result,json.loads((root/"slots-summary.json").read_bytes()))
        self.assertEqual(sum(r["correct"] for r in result["metrics"].values()),384)
        records[3]["initial_cache"]["count"] -= 1
        with self.assertRaises(ValueError):
            comparison(records)
