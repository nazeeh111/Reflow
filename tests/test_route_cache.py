"""Check matched process attribution and token accounting from the native CPU."""
from collections import Counter
import copy
from pathlib import Path
import unittest

from research import route_cache as cache

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "evidence/mac/native"


def old():
    raw = (DATA / "route-order.jsonl").read_bytes()
    return list(map(cache.strict_json, raw.splitlines())), cache.strict_json((DATA / "route-timing.json").read_bytes())


def fixture():
    ledger, observed = old()
    by_case = {}
    for k, entry in enumerate(observed["observations"]):
        trial, first, second = ledger[1 + 3*k:4 + 3*k]
        by_case[trial["process"], trial["api"], trial["setting"]] = (trial, first, second, entry)
    plan = list(cache.order())
    inputs = {"probe": "1"*64, "weights": cache.SPEC["weights"], "cpp": "3"*64, "harness": "4"*64,
              "driver": "5"*64, "scorer": "6"*64}
    out = [dict(configuration=cache.SPEC, inputs=inputs, plan=cache.identity(plan))]
    for c in plan:
        trial, a, b, entry = copy.deepcopy(by_case[c["round"], c["api"], c["setting"]])
        native = entry["worker"]
        if not c["reuse"]:
            b = copy.deepcopy(a)
            b["repeat"] = 1
            native[1] = dict(native[0], task=40)
        ready = trial["ready_s"]
        a["elapsed_s"] = a["attempt"]["elapsed_s"] + ready + .001
        b["elapsed_s"] = b["attempt"]["elapsed_s"] + .001
        wall = a["elapsed_s"] + b["elapsed_s"] + .5
        wake = dict(n=int(wall / .05), min=0, p50=0, p95=0, p99=0, max=0)
        out.append(dict(case=c, ready_s=ready, answers=[a, b], worker=native, wall_s=wall,
                        peak_child=1 << 30, wake_ms=wake, wake_sum_ms=0.))
    return out + [dict(stable=True)]


class RouteCache(unittest.TestCase):
    def test_native_pairs_and_observed_prompt_counts(self):
        from collections import Counter
        from tools.report import SENSITIVE
        path=DATA/"route-cache.jsonl"
        raw=path.read_bytes()
        self.assertIsNone(SENSITIVE.search(raw.decode("ascii")))
        self.assertEqual(cache.file_hash(path),"022578d774d69d4790548ec9098239efe5af356bada4f37755f6fdbce78c7494")
        rows=list(map(cache.strict_json,raw.splitlines()))
        summary=cache.readback(rows)
        saved=DATA/"route-cache-summary.json"
        self.assertEqual(cache.file_hash(saved),"d76e84a115e749153b729c45e83c5b8ecbec11da62c29f0bd2485df0c69cf865")
        self.assertEqual(summary,cache.strict_json(saved.read_bytes()))
        link=cache.strict_json((DATA/"route-link.json").read_bytes())
        self.assertEqual(link["binary"],rows[0]["inputs"]["probe"])
        self.assertEqual(link["cpp"],rows[0]["inputs"]["cpp"])
        self.assertEqual(len(link["archives"]),14)
        trials=rows[1:-1]
        self.assertEqual(Counter((r["case"]["reuse"],r["worker"][0]["prompt"],r["worker"][1]["prompt"])
                                  for r in trials),{(True,169,1):18,(False,169,169):18})
        for r in trials:
            a,b=r["answers"]
            self.assertEqual(a["correct"],r["case"]["setting"]=="plain")
            self.assertEqual(b["correct"],a["correct"] or r["case"]["reuse"])
        counts=summary["scores"].values()
        self.assertEqual([sum(x[k] for x in counts) for k in ("offers","complete","correct","eligible","late","credit")],
                         [72,72,45,52,41,18])
        self.assertEqual(summary["repeated"]["default"]["gained_correct"],9)
        self.assertEqual(summary["repeated"]["plain"]["lost_credit"],1)
        self.assertFalse(summary["measured_gpu"] or summary["serving_gain"] or summary["change_default"])

    def test_faster_chat_repeat_lost_credit_on_coverage(self):
        rows=list(map(cache.strict_json,(DATA/"route-cache.jsonl").read_bytes().splitlines()))
        off,on=rows[2:4]
        self.assertEqual([r["case"]["reuse"] for r in (off,on)],[False,True])
        self.assertEqual(on["case"],dict(off["case"],reuse=True))
        self.assertEqual(on["case"]["api"],"chat")
        self.assertTrue(all(r["answers"][1]["correct"] for r in (off,on)))
        self.assertLess(on["answers"][1]["elapsed_s"],off["answers"][1]["elapsed_s"])
        self.assertLess(off["answers"][1]["elapsed_s"],90)
        for row in (off,on):
            wake=row["wake_ms"]
            self.assertLess(wake["p99"],50)
            gap=abs(row["wall_s"]*1000-50*wake["n"]-row["wake_sum_ms"])
            self.assertEqual(gap>50+wake["max"],row is on)
        self.assertGreater(rows[18]["answers"][1]["elapsed_s"],90)
        self.assertLess(rows[19]["answers"][1]["elapsed_s"],90)

    def test_native_diagnostic_timing_and_prompt_counts(self):
        rows, observed = old()
        self.assertEqual(cache.route_order.review(rows)["offers"], 36)
        self.assertEqual(observed["source"], cache.file_hash(DATA / "route-order.jsonl"))
        self.assertEqual(len(observed["observations"]), 18)
        groups = Counter()
        for k, entry in enumerate(observed["observations"]):
            triplet = rows[1 + 3*k:4 + 3*k]
            self.assertEqual(entry["index"], k)
            self.assertEqual(entry["tuple_sha256"], cache.identity(triplet))
            native = entry["worker"]
            cache.check_timings(native)
            self.assertEqual([t["prompt"] for t in native], [169, 1])
            self.assertEqual([t["slot"] for t in native], [0, 0])
            for event, t in zip(triplet[1:], native, strict=True):
                self.assertGreaterEqual(event["attempt"]["elapsed_s"] * 1000, t["total_ms"])
                self.assertEqual(t["generated"], 38 if event["correct"] else 20)
            groups[triplet[0]["setting"]] += 1
        self.assertEqual(groups, {"plain": 9, "default": 9})

    def test_parse_only_complete_worker_timings(self):
        trace = [b"ignored output"]
        for task in (0, 21):
            for phase, ms, tokens in (("prompt eval", 212, 169), ("eval", 228, 20), ("total", 440, 189)):
                trace.append(f"I slot print_timing: id  0 | task {task} |  {phase} time =  {ms}.00 ms /  {tokens} tokens".encode())
        self.assertEqual(cache.timings(trace)[1]["generated"], 20)
        for bad in (trace[1:-1], trace + trace[1:], trace[:-1] + [trace[3]], trace[:4] + trace[1:4],
                    trace[:-1] + [trace[-1].replace(b"440.", b"441.")]):
            with self.assertRaises(ValueError):
                cache.timings(bad)

    def test_readback_counts_losses_and_does_not_require_hits(self):
        rows = fixture()
        result = cache.readback(rows)
        self.assertFalse(result["change_default"] or result["serving_gain"] or result["measured_gpu"])
        self.assertEqual(result["repeated"]["default"]["gained_correct"], 9)
        self.assertEqual(result["repeated"]["plain"]["gained_correct"], 0)
        self.assertEqual(sum(v["offers"] for v in result["scores"].values()), 72)
        rows[1]["worker"][1].update(prompt=169, total=169 + rows[1]["worker"][1]["generated"])
        self.assertEqual(cache.readback(rows)["repeated"]["default"]["reduced_prompt"], 8)
        rows[1]["wake_ms"]["n"] = 1
        self.assertEqual(cache.readback(rows)["scores"]["default/reuse/repeat"]["eligible"], 8)
        rows[-2]["peak_child"] = 3 << 30
        self.assertEqual(sum(v["eligible"] for v in cache.readback(rows)["scores"].values()), 68)

    def test_changed_argument_timing_or_order_fails_replay(self):
        good = fixture()
        for fault in ("order", "clock", "type", "number", "position", "missing", "outcome"):
            rows = copy.deepcopy(good)
            cell = rows[1]
            if fault == "order":
                rows[1], rows[2] = rows[2], rows[1]
            elif fault == "clock":
                cell["answers"][0]["elapsed_s"] = .001
            elif fault == "type":
                cell["answers"][1]["expected_function"][0] = 1
            elif fault == "number":
                cell["worker"][0]["generated"] += 1
            elif fault == "position":
                cell["answers"][1]["arguments"].reverse()
            elif fault == "missing":
                rows.pop(9)
            else:
                cell["answers"][1]["correct"] = False
            with self.assertRaises(ValueError, msg=fault):
                cache.readback(rows)
