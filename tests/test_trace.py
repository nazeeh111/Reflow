"""Verify numbers in the walk-through against the original public trace."""
import json
from pathlib import Path
import unittest


class RequestTrace(unittest.TestCase):
    def test_prompt_timeline_and_all_six_failed_answers(self):
        root=Path(__file__).resolve().parents[1]
        data=list(map(json.loads,(root/"evidence/serving/first-trace.jsonl").read_bytes().splitlines()))
        doc=(root/"docs/trace.md").read_text(encoding="utf-8")
        prompt=json.loads(doc.split("```json\n")[1].split("```")[0])
        self.assertIn(data[0]["runner_commit"],doc)
        self.assertIn(data[0]["weights"],doc)
        self.assertTrue(data[-1]["network_still_isolated"])
        for name,label in (("stock","Stock"),("reflow","Direct overlay"),("product","Product")):
            ready,a,b=[r for r in data if r.get("mode")==name]
            self.assertEqual([a["phase"],b["phase"]],["first","repeat"])
            for r in (a,b):
                self.assertEqual(r["prompt"],prompt)
                self.assertEqual(r["output"],"16")
                self.assertFalse(r["correct"])
                self.assertIn(name+"-"+r["phase"],data[-1]["failures"])
                self.assertEqual([r["timings"][k] for k in ("cache_n","prompt_n","predicted_n")],[0,22,3])
            values=[ready["startup_seconds"],a["timings"]["prompt_ms"],a["timings"]["predicted_ms"],
                    a["first_visible_ms"],a["elapsed_ms"],b["first_visible_ms"],b["elapsed_ms"]]
            line="| "+label+" | "+" | ".join(f"{v:.2f}" for v in values)+" |"
            self.assertIn(line,doc)
        first=data[2]
        self.assertEqual([p["phase"] for _,p in first["phases"]],["preparing","queued","prefill","generating"])
        for ms in [v for v,_ in first["phases"]]+[first["first_visible_ms"],first["elapsed_ms"]]:
            self.assertIn(f"| {ms:.3f} ms |",doc)
        self.assertIn(f'{first["phases"][2][0]-first["phases"][1][0]:.3f} ms',doc)
