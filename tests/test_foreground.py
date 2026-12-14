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
