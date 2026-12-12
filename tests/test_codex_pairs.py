import json
import time
import unittest
from unittest.mock import Mock

from research.codex_pairs import (BUDGET, Examine, ROUNDS, SETTINGS, completion,
                                  limits, order, task, MODES, MEMORY)


class AgentComparison(unittest.TestCase):
    def test_each_task_balances_order(self):
        for t in ("ticket","ticket-and-sum"):
            for mode in MODES:
                self.assertEqual(sum(task(i) == t and order(i)[0] == mode for i in range(ROUNDS)), 2)
        self.assertLess(BUDGET["warm"], BUDGET["cold"])
        self.assertEqual(SETTINGS["temperature"], 0)

    def test_tee_counts_usage_without_recording_output_or_changing_bytes(self):
        row = {}
        sink = Mock()
        tap = Examine(sink, row, time.monotonic())
        response = b"HTTP/1.1 200 OK\r\nX-Reflow-Queue-Ms: 1.1\r\nTransfer-Encoding: chunked\r\n\r\n"
        tap.write(response)
        data = b'data: {"type":"response.output_text.delta","delta":"private"}\n\n'
        data += b'data: {"type":"response.completed","response":{"usage":{"input_tokens":10,"output_tokens":3,"input_tokens_details":{"cached_tokens":1}}}}\r\n\r\n'
        framed = b"".join(b"1\r\n"+bytes([x])+b"\r\n" for x in data)+b"0\r\n\r\n"
        for i in range(0,len(framed), 23):
            tap.write(framed[i:i+23])
        self.assertEqual(b"".join(c.args[0] for c in sink.write.call_args_list), response+framed)
        self.assertNotIn("private", json.dumps(row))
        self.assertEqual([row[k] for k in ("queue_ms","inputs","outputs","hits")], [1.1,10,3,1])
        self.assertGreaterEqual(row["first_ms"], 0)

    def test_no_free_credit_for_missed_boundaries(self):
        row = dict(rss_complete=True, rss_samples=11, sampler_error=None, max_rss_gap_s=.08,
                   rss=MEMORY, host={"n":5,"p99":25})
        self.assertTrue(limits(row))
        for key, value in (("rss",MEMORY+1), ("rss_complete",False), ("max_rss_gap_s",.26),
                           ("host",{"n":4,"p99":51})):
            self.assertFalse(limits(dict(row,**{key:value})))
        query = dict(status=200, outputs=12, hits=1, inputs=5, queue_ms=1.5, elapsed_ms=3)
        result = dict(correct=True, responses_started=2, responses_completed=2)
        self.assertTrue(completion(result, [query,query]))
        self.assertFalse(completion(result, [query]))
        self.assertFalse(completion(result, [query,dict(query,hits=6)]))
        self.assertFalse(completion(result, [query,dict(query,status=429)]))

    def test_matching_freezes_only_initial_messages(self):
        from research.codex_pairs import FrozenStart
        start = FrozenStart("real question")
        def request(v):
            return dict(model="test", input=[dict(role="developer", content=v),
                                             dict(role="user", content="real question")])
        first = request("A")
        second = request("B")
        self.assertEqual(start.apply(first, True), first)
        self.assertEqual(start.apply(second, True), first)
        call = dict(type="function_call_output", call_id="live", output="real result")
        second["input"].append(call)
        self.assertEqual(start.apply(second, False)["input"], first["input"]+[call])
        with self.assertRaises(ValueError):
            start.apply(second, True)
        changed = request("A")
        changed["input"][1]["content"] = "different question"
        with self.assertRaises(ValueError):
            start.apply(changed, True)
        with self.assertRaises(ValueError):
            start.apply(dict(first, tools=[{"type":"different"}]), True)

    def test_instruction_comparison_keeps_workers_and_tool_outputs_fixed(self):
        from research.codex_pairs import QUALITY, implementation, with_check, CHECK
        self.assertEqual({implementation(x) for x in QUALITY},{"reflow"})
        original = "Read and add."
        example = {"input":[{"text":original},{"type":"function_call_output","output":"live data"}]}
        changed = with_check(example, original)
        self.assertEqual(changed["input"][0]["text"],original+" "+CHECK)
        self.assertEqual(changed["input"][1],example["input"][1])
        with self.assertRaises(ValueError):
            with_check(example,"unmatched")

    def test_observed_numerators_and_changed_followups(self):
        from pathlib import Path
        from research.codex_pairs import review
        folder = Path(__file__).resolve().parents[1]/"evidence"/"agent"
        for name in ("codex-pilot","codex-pairs"):
            data = list(map(json.loads,(folder/(name+".jsonl")).read_bytes().splitlines()))
            report = review(data)
            self.assertEqual(report,json.loads((folder/(name+"-summary.json")).read_text()))
            self.assertFalse(report["gain_claim"])
        self.assertEqual(report["results"]["reflow"]["warm"]["credits"],6)
        self.assertEqual(report["results"]["stock"]["warm"]["credits"],5)
        for phase in ("cold","warm"):
            self.assertEqual(report["comparison"][phase]["same_first_wire"],8)
            self.assertEqual(report["comparison"][phase]["same_all_bodies"],0)
        data[3]["rows"][0]["calls"][0]["hits"] = 9999999
        with self.assertRaises(ValueError):
            review(data)

    def test_absent_comparisons_are_unknown_and_prompt_effect_is_separate(self):
        from pathlib import Path
        from research.codex_pairs import review, CHECK
        folder = Path(__file__).resolve().parents[1]/"evidence"/"agent"
        def read(name):
            return list(map(json.loads,(folder/(name+".jsonl")).read_bytes().splitlines()))
        pilot = review(read("codex-pilot"))
        self.assertIsNone(pilot["comparison"]["cold"]["same_first_wire"])
        pairs = review(read("codex-pairs"))
        for stats in pairs["comparison"].values():
            self.assertIsNone(stats["same_base"])
            self.assertEqual(stats["comparable_pairs"]["before_instruction_initial"],0)
            self.assertEqual(stats["same_first_wire"],8)
        check = review(read("codex-check"))
        self.assertEqual(check,json.loads((folder/"codex-check-summary.json").read_bytes()))
        self.assertEqual(check["instruction"], CHECK)
        self.assertEqual(check["comparison"]["cold"]["same_base"],8)
        self.assertEqual(check["comparison"]["warm"]["lost_correct"],1)
        self.assertEqual(check["results"]["checked"]["cold"]["credits"],8)
        self.assertEqual(check["results"]["plain"]["cold"]["credits"],4)

    def test_instruction_repeat_retains_regression_and_separate_tool_output(self):
        from pathlib import Path
        from research.codex_pairs import review
        folder = Path(__file__).resolve().parents[1]/"evidence"/"agent"
        def read(stem):
            return list(map(json.loads,(folder/(stem+".jsonl")).read_bytes().splitlines()))
        rows = read("codex-check-repeat")
        first = read("codex-check")
        for k in ("engine","model","weights","codex","binaries","settings","instruction","context",
                  "slots","prefill","kernel_search_s","budgets","rss_limit","host_limit","max_gap_s"):
            self.assertEqual(rows[0]["configuration"][k],first[0]["configuration"][k])
        self.assertTrue(rows[0]["configuration"]["observe_later_sum"])
        self.assertEqual(len({x["sha256"] for x in first+rows if "file_draw" in x}),16)
        report = review(rows)
        self.assertEqual(report,json.loads((folder/"codex-check-repeat-summary.json").read_bytes()))
        for phase, credits, returned, lost in (("cold",7,3,1),("warm",8,4,0)):
            plain, checked = (report["results"][name][phase] for name in ("plain","checked"))
            self.assertEqual((plain["credits"],checked["credits"]),(7,credits))
            self.assertEqual(plain["later_sum"]["returned"],0)
            self.assertEqual(checked["later_sum"],dict(observed=8,returned=returned,
                             correct_with_sum=returned,correct_without_sum=credits-returned))
            diffs = report["comparison"][phase]
            self.assertEqual((diffs["same_first_cli"],diffs["same_base"],diffs["same_first_wire"]),(0,8,0))
            self.assertEqual(diffs["lost_correct"],lost)
        rows[3]["rows"][0]["result"].pop("later_sum_observed")
        with self.assertRaises(ValueError):
            review(rows)
