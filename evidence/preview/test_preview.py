"""Offline checks for the supplemental release evidence, including deliberately damaged copies."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from research.analyze import analyze
from . import replay, verify_preview


def records(path):
    return list(map(json.loads, path.read_bytes().splitlines()))


class PreviewEvidence(unittest.TestCase):
    def test_inventories_and_receipt(self):
        self.assertEqual(replay.inventories(), {"linux": 112, "macos": 111, "windows": 114})
        self.assertEqual(replay.installed(), {
            "passed": 324, "cancellations": 81,
            "extra_interrupted_prefills": 9, "extra_interrupted_decodes": 9,
        })

    def test_changed_file_list(self):
        record = json.loads((replay.HERE / "inventory.json").read_bytes())["payloads"][0]
        files = json.loads((replay.HERE / "files.json").read_bytes())[record["platform"]]
        replay.check_paths(files, record)
        files[next(iter(files))] = "0" * 64
        with self.assertRaisesRegex(ValueError, "File list"):
            replay.check_paths(files, record)

    def test_receipt_failures(self):
        original = json.loads((replay.HERE / "CHECKS.json").read_bytes())
        for change in ("case", "worker", "missing", "wrong", "pre", "decode", "count"):
            with self.subTest(change=change):
                data = copy.deepcopy(original)
                checks = next(iter(data["installers"].values()))["checks"]
                worker = checks["qwen35-08b/magnitude"]
                controls = worker["integrity"]["rows"]
                if change == "case":
                    row = worker["rounds"][1]
                    row["other.cancel"] = row.pop("messages.cancel")
                elif change == "worker":
                    del checks["qwen3-06b/llama"]
                elif change == "missing":
                    controls.pop()
                elif change == "wrong":
                    controls[0]["result"]["sha256"] = "0" * 64
                elif change == "pre":
                    controls[0]["observed"]["prefill"] = controls[0]["observed"]["prompt"]
                elif change == "decode":
                    controls[1]["observed"]["visible_chunks"] = 0
                else:
                    controls[0]["cancellations"] = 0
                with self.assertRaises(ValueError):
                    verify_preview.check_receipt(data)

    def test_changed_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                verify_preview.verify(root)
            fake = root / next(iter(verify_preview.PACKAGES))
            fake.write_bytes(b"incomplete")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_preview.verify(fake)
            receipt = root / "CHECKS.json"
            receipt.write_bytes((replay.HERE / "CHECKS.json").read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_preview.verify(root)

    def test_every_offer_and_control(self):
        earlier = records(replay.HERE.parent / "mac/preview-mixed.jsonl")
        current = records(replay.HERE / "mixed.jsonl")
        for ledger in (earlier, current):
            analyze(ledger)
        report = replay.compare(earlier, current)
        self.assertEqual(report["matched_predictions"], 33)
        self.assertEqual(report["restart_hits"], [0] * 6)
        self.assertEqual(report["intentional_reuse"], [3] * 3)
        common = 0
        for phase in report["phases"].values():
            fields = ("arrivals", "correct", "late", "rejected", "credited")
            self.assertEqual([phase["summary"][k] for k in fields], [5, 1, 5, 2, 0])
            common += sum(x["matching_completion"] is True for x in phase["offers"].values())
        self.assertEqual(common, 5)

    def test_lost_rejection_or_bad_prediction(self):
        for problem in ("rejection", "survivor", "stale_hit", "credit"):
            with self.subTest(problem=problem):
                ledger = records(replay.HERE / "mixed.jsonl")
                if problem == "rejection":
                    rows = ledger[6]["rows"]
                    rows.remove(next(x for x in rows if x["status"] == "rejected"))
                elif problem == "survivor":
                    ledger[1]["checks"]["survivor"][0][-1]["fingerprint"] = "0"
                elif problem == "stale_hit":
                    ledger[2]["post_cancel_hits"][1] = 2
                else:
                    ledger[7]["summary"]["credited"] = 1
                with self.assertRaises(ValueError):
                    analyze(ledger)
