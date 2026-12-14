import unittest
from reflow.desktop import memory_bar, segments
from reflow.models import CATALOG, GiB
from reflow.plan import estimate, Workload


class PresentationTests(unittest.TestCase):
    def test_capacity_strip_closes_without_negative_width(self):
        for n in (1, 4, 32):
            for available in (None, 0, 512, 2*GiB, 64*GiB):
                work = Workload(concurrency=n)
                plan = estimate(CATALOG["qwen3-06b"], work, available)
                for width in (1, 320, 720, 1440):
                    regions, edge = memory_bar(plan, width)
                    self.assertEqual(sum(v for _, v, _ in segments(plan)), plan["ram_needed"]+work.reserve)
                    self.assertTrue(all(0 <= start <= end <= width for start, end, _, _ in regions))
                    self.assertEqual([r[1] for r in regions[:-1]], [r[0] for r in regions[1:]])
                    if available is None:
                        self.assertIsNone(edge)
                    elif available < plan["ram_needed"] + work.reserve:
                        self.assertEqual(regions[-1][1], width)
                    else:
                        self.assertEqual(edge, width)

    def test_recover_at_requested_concurrency_before_suggesting_fewer_slots(self):
        from reflow.desktop import fit_advice, CONTEXT_OPTIONS
        from reflow.plan import local_plan
        from pathlib import Path
        for memory in (4,8,16):
            plan=local_plan(CATALOG["qwen3-06b"],Workload(32768,4),"cpu",Path.cwd(),ram=memory*GiB)
            if plan["fit"]=="likely":
                self.assertEqual(fit_advice(plan),"")
                continue
            ceiling=plan["estimated_context_limit"]
            context=max(n for n in CONTEXT_OPTIONS if n<=ceiling)
            self.assertIn(f"Keep 4 slots and try {context:,} tokens",fit_advice(plan))
            self.assertEqual(estimate(CATALOG["qwen3-06b"],Workload(context,4),memory*GiB)["fit"],"likely")
            self.assertNotIn("try",fit_advice(dict(plan,disk_margin=-1)))
            self.assertNotIn("try",fit_advice(dict(plan,fit="unknown")))
            self.assertIn("Try one request",fit_advice(dict(plan,estimated_context_limit=256,estimated_slot_limit=1)))
