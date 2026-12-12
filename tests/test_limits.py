import tempfile
from pathlib import Path
import unittest

from reflow.models import CATALOG, GiB
from reflow.plan import Workload, estimate, linux_headroom


class ServiceBounds(unittest.TestCase):
    def setUp(self):
        dest = tempfile.TemporaryDirectory()
        self.addCleanup(dest.cleanup)
        home = Path(dest.name)
        self.proc, self.mount = home/"proc/self", home/"cgroup"
        self.proc.mkdir(parents=True)
        self.group = self.mount / "user.slice"/"reflow.service"
        self.group.mkdir(parents=True)
        (self.proc/"cgroup").write_text("0::/user.slice/reflow.service\n")
        (self.mount/"memory.max").write_text("max")

    def plan(self):
        free = linux_headroom(16*GiB,self.proc,self.mount)
        return estimate(CATALOG["qwen35-08b"], Workload(), free)

    def test_check_each_ancestor_and_current_usage(self):
        self.assertEqual(self.plan()["fit"],"likely")
        (self.group/"memory.max").write_text(str(2*GiB))
        (self.group/"memory.current").write_text(str(GiB))
        self.assertEqual(self.plan()["ram_available"],GiB)
        self.assertEqual(self.plan()["fit"],"over-budget")
        (self.group/"memory.max").write_text("max")
        parent = self.group.parent
        (parent/"memory.max").write_text(str(8*GiB))
        (parent/"memory.current").write_text(str(6*GiB))
        self.assertEqual(self.plan()["ram_available"],2*GiB)
        self.assertEqual(self.plan()["fit"],"over-budget")
        (parent/"memory.high").write_text(str(5*GiB))
        self.assertEqual(self.plan()["ram_available"],0)

    def test_delegated_mount_and_inaccessible_limit(self):
        (self.proc/"cgroup").write_text("0::/tenant/user.slice/reflow.service\n")
        (self.proc/"mountinfo").write_text(f"10 9 0:1 /tenant {self.mount.as_posix()} rw - cgroup2 cgroup rw\n")
        (self.group/"memory.max").write_text(str(GiB))
        with self.assertRaises(OSError):
            self.plan()
        (self.group/"memory.current").write_text("0")
        self.assertEqual(self.plan()["ram_available"],GiB)
        (self.proc/"cgroup").write_text("0::/../other\n")
        with self.assertRaises(ValueError):
            self.plan()

    def test_namespace_root_and_v1_limits(self):
        (self.proc/"cgroup").write_text("0::/\n")
        (self.mount/"memory.max").write_text(str(2*GiB))
        (self.mount/"memory.current").write_text("0")
        self.assertEqual(self.plan()["fit"],"over-budget")
        (self.proc/"cgroup").write_text("8:memory:/user.slice/reflow.service\n")
        (self.proc/"mountinfo").write_text(f"10 9 0:1 / {self.mount.as_posix()} rw - cgroup cgroup rw,memory\n")
        (self.group/"memory.limit_in_bytes").write_text(str(3*GiB))
        (self.group/"memory.usage_in_bytes").write_text(str(GiB))
        self.assertEqual(self.plan()["ram_available"],2*GiB)
