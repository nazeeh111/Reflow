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
