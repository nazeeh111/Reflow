import unittest
from unittest.mock import patch

from research.foreground import DesktopTimer


class Window:
    shown=True

    def after(self,delay,fn,due):
        self.pending=(fn,due)

    def winfo_viewable(self):
        return self.shown

    def fire(self,offset):
        fn,due=self.pending
        with patch("research.foreground.time.perf_counter",return_value=due+offset):
            fn(due)


class Foreground(unittest.TestCase):
    def test_final_callback_and_new_window(self):
        root=Window()
        timer=DesktopTimer(root)
        with timer:
            root.fire(.04)
            root.fire(.07)
        self.assertEqual(timer.delay["n"],2)
        self.assertAlmostEqual(timer.delay["p99"],70,places=3)
        with timer:
            root.fire(-.001)
        self.assertEqual(timer.delay["n"],1)
        self.assertEqual(timer.delay["max"],0)

    def test_reject_hidden_or_stopped_ui(self):
        root=Window()
        timer=DesktopTimer(root)
        with self.assertRaisesRegex(RuntimeError,"hidden"),timer:
            root.shown=False
            root.fire(.01)
        with patch.object(timer.cv,"wait_for",return_value=False),self.assertRaisesRegex(RuntimeError,"stopped"),timer:
            pass


class HostControls(unittest.TestCase):
    def test_visible_and_background_intervals_and_zero_credit_evidence(self):
        import json
        from pathlib import Path
        from research import host_delay, activity
        folder=Path(__file__).resolve().parents[1]/"evidence/qualification"
        jobs=set()
        for tag in ("first","desktop","26","activity"):
            d=json.loads((folder/("mac-timer-"+tag+".json")).read_bytes())
            jobs.add(d["job"])
            self.assertEqual((d["header"]["cores"],d["header"]["arch"],d["header"]["gpu"]),(3,"arm64",False))
            stages=activity.STAGES if tag=="activity" else host_delay.STAGES
            self.assertEqual(len(d["rows"]),len(stages))
            for row,(n,measured) in zip(d["rows"],stages):
                self.assertEqual(row["busy"],n)
                self.assertGreaterEqual(row["elapsed_s"],25)
                self.assertEqual(row["activity" if tag=="activity" else "monitor"],measured)
                for k in ("event_ms","sleep_ms","select_ms")+(("tk_ms",) if tag!="first" else ()):
                    self.assertGreater(row[k]["n"],100)
                    self.assertGreater(row[k]["p99"],50)
                self.assertEqual(row["sample_work_ms"]["n"]>0,row["monitor"])
                if tag=="activity":
                    self.assertEqual((row["background_policy"],row["client_qos"]),(0,21))
        self.assertEqual(jobs,{151478244460,151482464516,151484809399,151487115908})
