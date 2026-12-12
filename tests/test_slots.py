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

    def test_four_permit_reuse_and_cold_costs(self):
        import json
        from pathlib import Path
        from research.slots import comparison
        root = Path(__file__).resolve().parents[1]/"evidence/serving"
        records = list(map(json.loads,(root/"four.jsonl").read_bytes().splitlines()))
        result = comparison(records)
        self.assertEqual(result,json.loads((root/"four-summary.json").read_bytes()))
        self.assertEqual([result["metrics"][f"reuse-{n}-warm"]["credited"] for n in (2,4)],[28,43])
        self.assertEqual(result["two_minus_four"]["reuse-warm"]["matched_hits"],43)
        self.assertEqual(sum(r["credited"] for k,r in result["metrics"].items() if k.endswith("cold")),0)
        self.assertEqual(sum(r["arrivals"] for r in result["metrics"].values()),384)

    def test_serial_history_is_distinct_from_scheduled_arrivals(self):
        from unittest.mock import patch
        import time
        from research.paired import phase
        seen = []
        def record(port,key,task,origin,ready):
            seen.append((task["id"],task["at_ms"],origin,ready))
            time.sleep(.01)
            return dict(status="complete",correct=True,budget_ms=12000,output_tokens=1,first_ms=2,
                        e2e_ms=10,dispatch_wait_ms=0,server_queue_ms=0,stream_gaps_ms=[])
        tasks = workload(5,True)
        self.assertEqual(ordering(0,4,True),((4,True),(2,True)))
        self.assertEqual(ordering(1,4,True),((2,True),(4,True)))
        with patch("research.paired.group_rss",return_value=100), patch("research.paired.request",record):
            phase("prime",tasks,11,99,"local",serial=True)
        self.assertEqual([x[:2] for x in seen],[(i,0) for i in range(8)])
        self.assertTrue(all(a[2] < b[2] for a,b in zip(seen,seen[1:])))
        self.assertEqual(tasks[-1]["at_ms"],300)
