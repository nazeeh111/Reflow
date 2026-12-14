"""Check the published decision and its two-call intervals without a model."""
from collections import Counter
from itertools import product
import json
import math
from pathlib import Path
import unittest

from research.selection import compare

ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/"evidence/serving"
NAMES=("08b-a","08b-b","2b","4b")


def exact_interval(values):
    """All ordered samples of six rounds, counting equal outcomes with multiplicity."""
    if len(values)!=6:
        raise ValueError("expected six rounds")
    counts=Counter(map(sum,product(values,repeat=6)))
    def quantile(p):
        position=math.ceil(46656*p)
        for amount in sorted(counts):
            position-=counts[amount]
            if position<=0:
                return amount/6
        raise AssertionError("incomplete enumeration")
    return [quantile(.025),quantile(.975)]


class PublishedToolInstruction(unittest.TestCase):
    def test_all_offers_controls_and_intervals(self):
        results=json.loads((DIR/"selection-summary.json").read_bytes())
        raw=[list(map(json.loads,(DIR/f"selection-{n}.jsonl").read_bytes().splitlines())) for n in NAMES]
        self.assertEqual(compare(raw),results)
        identity=json.loads((DIR/"selection-build.json").read_bytes())
        self.assertEqual(identity["build"],results["build"])
        self.assertEqual((identity["run"],identity["job"]),(49027284115,150802699426))
        self.assertEqual(results["revision"],identity["revision"])
        self.assertEqual(results["unique_bodies"],432)
        self.assertTrue(results["primary_passed"] and results["controls_passed"] and results["quality_criteria_met"])
        self.assertFalse(results["serving_gain"])
        self.assertIsNone(results["hardware_payback"])
        records=json.loads((ROOT/"evidence/runs.json").read_bytes())
        total=0
        for name,data,original in zip(NAMES,raw,(182,160,216,216),strict=True):
            cfg=data[0]["configuration"]
            self.assertEqual(records[f"serving/selection-{name}.jsonl"]["run"],identity["run"])
            self.assertEqual(cfg["pair"],identity["build"])
            panel=results["panels"][cfg["model"]+"/"+cfg["panel"]]
            stats=panel["statistics"]
            self.assertEqual([panel[k] for k in ("lost","lost_correct","automatic_differences")],[0,0,0])
            for arm,expected in (("injected",original),("grammar",216)):
                a=stats["accounting"][arm]
                total+=a["offers"]
                self.assertEqual((a["credit"],a["correct"],a["offers"]),(expected,expected,216))
                self.assertEqual(sum(a[k] for k in ("not_completed","late","rejected","invalid_passes")),0)
            for label in ("first","repeat"):
                primary=stats["groups"][label+"-mandatory-2"]
                self.assertEqual(primary["paired_95"],exact_interval(primary["deltas"]))
                self.assertEqual(primary["gained"],{"08b-a":13,"08b-b":18}.get(name,0))
        self.assertEqual(total,1728)
