"""Offline negative checks for the CPU encoding comparison."""
import unittest

from tools import check_encoding as m


class Encoding(unittest.TestCase):
    def test_same_text_and_tokenization_are_separate_claims(self):
        prior=[dict(text="x",tokens=[2,4],same_text_reference=[2,4]) for _ in range(8)]
        other=[dict(text="x",tokens=[2,4]) for _ in range(8)]
        prior[1]["same_text_reference"]=[2,3]
        other[2]["tokens"]=[2,3,6]
        other[3]["text"]="y"
        data=dict(header={},combined_rejected=True,cases=prior)
        result=m.summary(data,other)
        rows=result["rows"]
        self.assertTrue(result["combined_rejected"])
        self.assertEqual(sum(r["same_reencoding"] for r in rows),7)
        self.assertEqual(sum(r["same_ids"] for r in rows),7)
        self.assertEqual(sum(r["same_text"] for r in rows),7)
        self.assertEqual(rows[2]["common_prefix"],1)
        with self.assertRaises(ValueError):
            m.summary(data,other[:-1])
        other[5]["tokens"]=[False]
        with self.assertRaises(ValueError):
            m.summary(data,other)

    def test_recorded_native_encodings_block_unmatched_controls(self):
        from tools import encoding_control as c
        rows=c.controls()
        self.assertEqual([r["index"] for r in rows if not r["same_text"]],[2,6])
        for r in rows:
            same=r["mode"]!="tools"
            self.assertEqual(r["native_prompt"]==r["reference_prompt"],same)
            self.assertEqual(r["native_ids"]==r["reference_ids"],same)
            self.assertEqual(r["same_ids"],same)
            self.assertEqual(r["native_count"]-r["reference_count"],0 if same else 14)
        template=c.trial_template("original template")
        self.assertEqual(template.count(c.REQUIRED),1)
        self.assertTrue(template.endswith("original template"))
        self.assertNotIn("lookup",template)
