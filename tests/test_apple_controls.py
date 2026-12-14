"""Bind both probes to their exact sources, including the first failed native check."""
import copy
from pathlib import Path
import unittest

from research import apple_controls as controls


def read(label):
    root=Path(__file__).resolve().parents[1]/"evidence/mac/native"
    return controls.public_rows((root/(label+".jsonl")).read_bytes())


class AppleCPU(unittest.TestCase):
    def test_actual_arm_probes_separate_ids_clearing_and_all_logits(self):
        actual=read("default")
        self.assertEqual(len(actual),2)
        first=controls.recount(actual[1])
        self.assertEqual(first,dict(greedy=11,identical=4,cleared=True,prefix_tokens=3,passed=False))
        for key in ("replay","prefill"):
            a,b=actual[1]["checks"][key]
            self.assertEqual(a,b)
        single=read("no-repack")
        self.assertEqual(controls.source("plain").replace(b"    mp.use_extra_bufts = false;\n",b""),
                         controls.source("default"))
        self.assertEqual(actual[0]["configuration"]["images"],single[0]["configuration"]["images"])
        self.assertNotEqual(actual[0]["configuration"]["binary"],single[0]["configuration"]["binary"])
        self.assertEqual(controls.recount(single[1])["identical"],11)
        plain=read("plain-library")
        self.assertEqual(controls.cpu.file_hash(controls.ROOT/"research/cpu_probe.cpp"),
                         plain[0]["configuration"]["probe_source"])
        self.assertTrue(all(controls.recount(t)["passed"] for t in plain[1:4]))
        self.assertEqual(plain[-1],{"finished":True,"identities_stable":True})

    def test_only_verified_numerical_ids_are_allowed_to_leave_the_probe(self):
        for raw in (b'{"token":"example"}', b'{"input":{"token":7}}', b'{"secret":"unexpected"}'):
            with self.assertRaises(ValueError):
                controls.public_rows(raw)

    def test_controls_reject_missing_or_inconsistent_evidence(self):
        base=read("no-repack")[1]
        for change in (lambda r:r["checks"].pop("survivor"),lambda r:r["checks"]["replay"][1].pop(),
                       lambda r:r["checks"]["prefill"][1][0].update(fingerprint="f"),
                       lambda r:r["cancel"].update(retained=1),lambda r:r.update(prefix_tokens=True),
                       lambda r:r.update(post_cancel_hits=[1,0]),lambda r:r["partial"].update(kv_before=1)):
            row=copy.deepcopy(base)
            change(row)
            with self.assertRaises(ValueError):
                controls.recount(row)

    def test_disjoint_binaries_same_library_and_three_ordered_pairs_per_model(self):
        cfg=dict(controls.plan(),binaries=dict(default="0"*64,plain="1"*64),
                 revision="b"*40,processor="Apple M1",cores=3,run=8)
        source=read("no-repack")[1]
        rows=[dict(configuration=cfg,id=controls.identity(cfg))]
        for m,a,i in controls.ORDER:
            rows.append(dict(model=m,arm=a,repeat=i,seconds=1,images={"libllama":"c"*64},control=source))
        rows.append(dict(verified_end=True))
        self.assertFalse(controls.grade(rows)["serving_gain"])
        for change in (lambda d:d.pop(3),lambda d:d[4].update(arm="different"),
                       lambda d:d[5].update(images={"libllama":"0"*64}),lambda d:d[-1].update(verified_end=False)):
            altered=copy.deepcopy(rows)
            change(altered)
            with self.assertRaises(ValueError):
                controls.grade(altered)
