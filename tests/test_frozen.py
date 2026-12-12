from pathlib import Path
import tempfile
import unittest

from research.frozen import copy_snapshot, snapshot, exclude
from research.paired import new_workload
from research.measure import identity


class FrozenCache(unittest.TestCase):
    def test_copies_are_verified_and_independent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "master"
            source.mkdir()
            with self.assertRaises(ValueError):
                snapshot(source)
            (source / "program").write_bytes(b"one")
            original = snapshot(source)
            first = copy_snapshot(source, root / "first", original)
            (first / "program").write_bytes(b"two")
            self.assertNotEqual(snapshot(first), original)
            self.assertEqual(snapshot(source), original)
            self.assertEqual(snapshot(copy_snapshot(source, root / "second", original)), original)
            with self.assertRaises(ValueError):
                copy_snapshot(first, root / "third", original)
            with self.assertRaises(ValueError):
                copy_snapshot(source, first, original)

    def test_held_out_data_excludes_previous_ledger(self):
        used = exclude(Path(__file__).resolve().parents[1] / "evidence/serving/paired.jsonl")
        self.assertGreaterEqual(len(used), 40)
        old = used.copy()
        _, tasks = new_workload("qwen35-08b", used)
        self.assertFalse(old.intersection(identity(t["body"]) for t in tasks))

    def test_disabling_reuse_does_not_change_the_work(self):
        from research.paired import jobs
        a = jobs(42, "qwen35-08b")
        b = jobs(42, "qwen35-08b", reuse=False)
        for task in b:
            self.assertFalse(task["body"]["cache_prompt"])
            task["body"]["cache_prompt"] = True
        self.assertEqual(a, b)
