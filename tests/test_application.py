import json
from pathlib import Path
import unittest

from research.application import agent, product
from research.audit import verify


def read(name):
    p = Path(__file__).resolve().parents[1]/"evidence"/name
    return list(map(json.loads,p.read_bytes().splitlines()))


class RecordedApplication(unittest.TestCase):
    def test_three_offline_smokes_and_lookup_evidence(self):
        seen = set()
        for suffix in ("","-2","-3"):
            data = read("agent/qwen35-4b-smoke"+suffix+".jsonl")
            result = agent(data)
            self.assertEqual((result["passed_checks"], result["correct"]),(12,1))
            seen.add(data[-2]["input_sha256"])
        self.assertEqual(len(seen),3)
        data = read("agent/qwen35-4b-v3.jsonl")
        self.assertEqual(agent(data)["correct"],5)
        data[2]["file_observed"] = False
        with self.assertRaises(ValueError):
            agent(data)

    def test_queue_counters_and_deadlines(self):
        data = read("serving/admission-4b.jsonl")
        report = product(data)
        for key,expected in (("fifo-8",43),("deadline-8",53)):
            self.assertEqual(sum(p["credited"] for p in report["settings"][key].values()), expected)
        data[3]["counter_delta"]["rejected"] += 1
        with self.assertRaises(ValueError):
            product(data)

    def test_before_after_forecast_separate_from_serving(self):
        before = product(read("serving/product-initial.jsonl"))
        self.assertLess(before["estimate"],before["observed_setup"])
        for name in ("product-08b","product-4b"):
            after = product(read("serving/"+name+".jsonl"))
            self.assertGreater(after["estimate"],max(after["observed_setup"],after["observed_service"]))
            self.assertEqual(after["calibration"]["correct"],6)
            self.assertFalse(after["gain_claim"])

    def test_snapshot_and_no_reuse_controls(self):
        for name in ("frozen","no-reuse"):
            rows = read("serving/"+name+".jsonl")
            report = verify(rows)
            self.assertTrue(report["integrity_qualified"])
            self.assertEqual(report["matched_pairs"]["fixed"]["cold"]["identical_input_counts"],40)
            if name == "no-reuse":
                self.assertEqual(report["matched_pairs"]["fixed"]["cold"]["lost_correct"],1)
                next(x for x in rows if "stage" in x)["phases"][0]["rows"][0]["cached_tokens"] = 1
            else:
                next(x for x in rows if "stage" in x)["snapshot_before"]["bytes"] += 64
            with self.assertRaises(ValueError):
                verify(rows)

    def test_transport_timeouts_and_controls_stay_in_denominator(self):
        for mode, counts, warm in (("reuse",[42,3,36,4],[25,20]), ("disabled",[44,45,43,47],[0,0])):
            rows = read(f"serving/admission-{mode}.jsonl")
            result = product(rows)
            states = result["settings"]
            observations = [v[s] for v in states.values() for s in ("cold","warm")]
            self.assertEqual([p["transport_timeouts"] for p in observations],counts)
            self.assertEqual([v["warm"]["credited"] for v in states.values()],warm)
            for p in observations:
                self.assertEqual(sum(p["observed_outcomes"].values()),80)
                self.assertEqual(p["arrivals"], p["failed"]+p["correct"])
                self.assertEqual(p["rejected"],0)
                if mode=="disabled":
                    self.assertEqual(p["observed_hits"],0)
            rows[3]["rows"].pop()
            with self.assertRaises(ValueError):
                product(rows)

    def test_published_application_statistics(self):
        directory = Path(__file__).resolve().parents[1] / "evidence"
        summary = json.loads((directory / "application-summary.json").read_bytes())
        index = json.loads((directory / "runs.json").read_bytes())
        # Planner and paired experiments have their own graders. Use the
        # original artifact type so file names cannot silently select one.
        agents = {p.relative_to(directory).as_posix() for p in (directory / "agent").glob("*.jsonl")}
        self.assertEqual(agents, {name for name in index if name.startswith("agent/")})
        paths = [directory/name for name in agents if index[name]["artifact"] == "observations.jsonl"]
        for stem in ("product-","admission-"):
            paths.extend((directory / "serving").glob(stem+"*.jsonl"))
        self.assertEqual(set(summary),{p.name for p in paths})
        for p in paths:
            rows = list(map(json.loads,p.read_bytes().splitlines()))
            grader = product if p.parent.name == "serving" else agent
            self.assertEqual(summary[p.name],grader(rows))
