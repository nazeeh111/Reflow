import unittest
from unittest.mock import patch

from research import arithmetic as study


class ArithmeticStudy(unittest.TestCase):
    def test_exact_original_chat_and_balanced_new_rounds(self):
        data=list(study.jobs(9887))
        self.assertEqual(len({(t["a"],t["b"]) for t in data}),15)
        self.assertEqual(len({t["request"] for t in data}),45)
        self.assertEqual(len({tuple(t["variant"] for t in data[i:i+3]) for i in range(9,45,3)}),6)
        for a,b in study.FIRST:
            with patch.object(study.client,"post",return_value=[
                    {"choices":[{"finish_reason":"stop","delta":{"content":"0"}}]},"[DONE]"]) as post:
                list(study.client.chat(1,"test",study.ALIAS,f"Return only the integer result of {a} + {b}.",32))
                self.assertEqual(study.body("original",a,b),post.call_args.args[3])

    def test_only_exact_replies_earn_credit(self):
        for bad in ("result is 6","2 + 4 = 6","06","6.0",'<think></think>6'):
            self.assertIsNone(study.decode_number(bad,"original"))
        for bad in ('{"n":"6"}','{"n":true}','{"n":6.0}','{"n":6,"n":6}','{"n":6,"x":1}'):
            self.assertIsNone(study.decode_number(bad,"schema"))
        self.assertEqual(study.decode_number('{"n":6}',"schema"),6)
        self.assertEqual(study.decode_number(" 6 ","digits"),6)
        self.assertNotIn("private",str(study.shape("private message")))

    def test_preserved_linux_worker_observations(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]/"evidence/serving"
        data=list(map(study.client.strict_json,(root/"arithmetic.jsonl").read_bytes().splitlines()))
        report=study.review(data)
        self.assertEqual(report,study.client.strict_json((root/"arithmetic-summary.json").read_bytes()))
        self.assertEqual(data[2]["calibration"]["outcomes"]["unexpected_text"],3)
        for name,record in report["totals"].items():
            self.assertEqual(record["completed"],15)
            self.assertEqual((record["original"],record["new"]),(3,12) if name=="schema" else (0,0))
        for row in data[4:-1]:
            if row["task"]["variant"]=="schema":
                self.assertEqual(row["shape"]["numbers"],[str(row["value"])])
                self.assertIs(type(row["value"]),int)
