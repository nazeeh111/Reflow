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

    def test_changed_worker_cannot_start_a_selected_tool_profile(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from queue import Queue
        import asyncio
        import threading
        from reflow.desktop import Desktop

        for selected,actual,expected in [(False,None,"server-ready"),(True,"separate","server-ready"),
                                         (True,None,"server-exit"),(True,"repeat","server-exit")]:
            ui=SimpleNamespace(server_thread=None, stop=threading.Event(), home="isolated", events=Queue(),
                               status=Mock(), controls=Mock(), current=lambda:("qwen35-08b",Workload()),
                               portable=SimpleNamespace(get=lambda:False),
                               tool_settings=SimpleNamespace(get=lambda:selected))
            seen=[]
            async def run(home,name,work,**kw):
                seen.append(kw["tuning_seconds"])
                kw["ready"]({"tool_hint":actual})
                await asyncio.sleep(0)
            with patch("reflow.desktop.run_server",new=run):
                Desktop.toggle(ui)
                ui.server_thread.join(5)
            self.assertFalse(ui.server_thread.is_alive())
            self.assertEqual(seen,[2 if selected else None])
            event,_,error=ui.events.get_nowait()
            self.assertEqual(event,expected)
            if expected=="server-exit":
                self.assertIn("worker changed",error)
                self.assertTrue(ui.events.empty())
            else:
                self.assertIsNone(error)
                self.assertEqual(ui.events.get_nowait(),("server-exit",None,None))
