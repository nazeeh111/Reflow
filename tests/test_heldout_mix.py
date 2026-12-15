"""One cold/warm replay, including jobs rejected after a long queue."""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from research.analyze import analyze
from research.cpu_replication import excluded
from research.measure import file_hash, identity
from research.replay_cpu import workload

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / "evidence/mac"
RUN = MAC / "heldout"


def read(path):
    return list(map(json.loads, path.read_bytes().splitlines()))


class HeldOutMix(unittest.TestCase):
    def test_new_combination_and_source_bindings(self):
        self.assertEqual(file_hash(RUN / "selection.jsonl"),
                         "d24178bf83a28a97256b469b5c24a9f3c55ab828a7e4eca4a0025cd540ab5bd5")
        plan, draw = read(RUN / "selection.jsonl")
        self.assertEqual(plan["source"], "9588465c7f960b02a083ba461734283eeb6c171e")
        self.assertEqual(file_hash(RUN / "plan.md"), plan["registered"])
        prior = excluded()
        for n in (1, 2):
            for row in read(MAC / "native/replication" / f"panel-{n}.jsonl"):
                if "workload" in row:
                    self.assertEqual(row["id"], identity(row["workload"]))
                    prior.add(row["id"])
        self.assertEqual(len(prior), 38)
        self.assertEqual(sorted(prior), plan["excluded"])
        self.assertIs(draw["accepted"], True)
        self.assertNotIn(draw["id"], prior)
        header, _, _, mix, cold, warm, _ = read(RUN / "mixed.jsonl")
        self.assertEqual(mix["workload"], workload(draw["seed"]))
        self.assertEqual(mix["seed"], draw["seed"])
        self.assertEqual({identity(mix["workload"]), mix["id"], cold["workload_id"],
                          warm["workload_id"]}, {draw["id"]})
        config = header["configuration"]
        self.assertEqual(config["weights"], plan["weight"])
        self.assertEqual(config["binary"], plan["binary"])
        for field, name in (("probe_source", "cpu_probe.cpp"), ("harness", "replay_cpu.py"),
                            ("metrics", "measure.py")):
            self.assertEqual(config[field], plan["sources"][name])

    def test_prior_prompts_and_completed_outputs(self):
        old = read(MAC / "replication/panel-2.jsonl")
        ledger = read(RUN / "mixed.jsonl")
        self.assertFalse(analyze(ledger)["held_out"])
        tasks = ledger[3]["workload"]
        matches = {v["round"]: {t["name"] for t in v["workload"] if t in tasks}
                   for v in old if "workload" in v}
        self.assertEqual({n: names for n, names in matches.items() if names},
                         {1: {"sum", "related"}, 4: {"json", "sequence", "code"}})
        prior = {(r["phase"], t["name"]): t for r in old if "rows" in r
                 and r["policy"] == "prefix" and r["threads"] == "split"
                 for t in r["rows"] if t["name"] in matches[r["round"]]}
        self.assertEqual(len(prior), 10)
        checked = 0
        for phase in ledger[4:6]:
            for task in phase["rows"]:
                if task["status"] != "complete":
                    continue
                previous = prior[phase["phase"], task["name"]]
                self.assertEqual(previous["status"], "complete")
                for key in ("output", "ids", "logits", "correct"):
                    self.assertEqual(previous[key], task[key])
                checked += 1
        self.assertEqual(checked, 7)

    def test_deadlines_and_clears(self):
        self.assertEqual(file_hash(RUN / "mixed.jsonl"),
                         "c25ac8e024b2d4b9afa1ac4726c2f980ed0cedf3f52c28b7ce2ad551723297e6")
        rows = read(RUN / "mixed.jsonl")
        analyze(rows)
        _, check, _, _, cold, warm, end = rows
        self.assertEqual(end, {"finished": True, "identities_stable": True})
        self.assertEqual(check["post_cancel_hits"], [0, 0])
        self.assertEqual(check["prefix_tokens"], 3)
        for key, before in (("cancel", 7), ("partial", 2)):
            self.assertEqual(check[key], {"kv_before": before, "retained": 0})
        self.assertEqual(sum(len(a) for a, b in check["checks"].values() if a == b), 11)
        for phase, panel, missed in (("cold", cold, {"sequence"}),
                                     ("warm", warm, {"sequence", "code"})):
            self.assertEqual(panel["phase"], phase)
            tasks = panel["rows"]
            self.assertEqual(len(tasks), 5)
            self.assertEqual({t["name"] for t in tasks if t["correct"]}, {"sum", "related"})
            self.assertEqual({t["name"] for t in tasks if t["status"] == "rejected"}, missed)
            self.assertTrue(all(t["latency_ms"] > t["budget_ms"] for t in tasks))
            self.assertEqual(panel["summary"]["credited"], 0)
            changed = deepcopy(rows)
            changed[4 if phase == "cold" else 5]["summary"]["rejected"] = 0
            with self.assertRaises(ValueError):
                analyze(changed)
