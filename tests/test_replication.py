import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research import cpu_replication as rep


class IndependentMixes(unittest.TestCase):
    def test_archived_draw_cannot_authorize_other_ledgers(self):
        original=rep.ROOT/"evidence/mac/replication"
        self.assertEqual(len(rep.excluded(archive=True)),6)
        self.assertEqual(len(rep.excluded()),22)
        plan,seeds=rep.read_draw(original/"draw.jsonl")
        for seed in seeds:
            self.assertFalse(rep.register(rep.excluded(),seed))
        self.assertNotEqual(rep.settings()["sources"]["analyze.py"],plan["settings"]["sources"]["analyze.py"])
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            for source in original.glob("*.jsonl"):
                (folder/source.name).write_bytes(source.read_bytes())
            rep.read_draw(folder/"draw.jsonl")
            altered=folder/"panel-2.jsonl"
            altered.write_bytes(altered.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError,"original ledgers"):
                rep.read_draw(folder/"draw.jsonl")
            altered.write_bytes((original/altered.name).read_bytes())
            f=folder/"draw.jsonl"
            entries=list(map(json.loads,f.read_bytes().splitlines()))
            entries[0]["plan"]["settings"]["sources"]["analyze.py"]="a"*64
            entries[0]["id"]=rep.identity(entries[0]["plan"])
            f.write_text("".join(json.dumps(r)+"\n" for r in entries))
            with self.assertRaisesRegex(ValueError,"settings changed"):
                rep.read_draw(f)

    def test_draw_before_measurement_and_no_repeated_panel(self):
        seen=rep.excluded()
        self.assertIn(rep.identity(rep.replay_cpu.workload(10)),seen)
        self.assertFalse(rep.register(seen,10))
        candidates=[10]
        for _ in (1,2):
            seed=next(i for i in range(5000) if rep.register(seen,i))
            candidates.extend([seed,seed])
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/"trial"
            with patch.object(rep.secrets,"randbits",side_effect=candidates):
                _,seeds=rep.freeze(folder,Path(__file__),"fixture")
            self.assertEqual(seeds,candidates[1::2])
            draw=folder/"draw.jsonl"
            rows=list(map(json.loads,draw.read_bytes().splitlines()))
            self.assertEqual([d["accepted"] for d in rows[1:]],[False,True,False,True])
            rows[1]["accepted"]=True
            draw.write_text("".join(json.dumps(d)+"\n" for d in rows))
            with self.assertRaises(ValueError):
                rep.read_draw(draw)
            with self.assertRaises(FileExistsError):
                rep.freeze(folder,Path(__file__),"fixture")

    def test_observed_panels_all_arrivals_fingerprints_and_late_failures(self):
        folder=rep.ROOT/"evidence/mac/replication"
        report=rep.verify(folder)
        self.assertEqual(report,json.loads((folder/"report.json").read_bytes()))
        self.assertFalse(report["runtime_gain"])
        self.assertIsNone(report["hardware_payback"])
        self.assertEqual(report["distinct_new_mixes"],16)
        pairs=late=0
        timely=dict.fromkeys(rep.POLICIES,0)
        for index,panel in enumerate(report["panels"],1):
            result=panel["results"]
            self.assertEqual((result["integrity_trials"],result["arrivals_including_interruption"]),(3,320))
            self.assertEqual((panel["compared"],panel["differences"]),(480,0))
            pairs+=panel["compared"]
            raw=list(map(json.loads,(folder/f"panel-{index}.jsonl").read_bytes().splitlines()))
            for rec in raw:
                if "integrity" in rec:
                    self.assertEqual(rec["post_cancel_hits"],[0,0])
                    self.assertEqual(rec["partial"],{"kv_before":2,"retained":0})
                    self.assertEqual(rec["cancel"],{"kv_before":7,"retained":0})
                    self.assertEqual(rec["prefix_tokens"],3)
                if "rows" not in rec:
                    continue
                self.assertTrue(rec["summary"]["eligible"])
                for t in rec["rows"]:
                    self.assertEqual(t["status"],"complete")
                    self.assertEqual(t["correct"],t["name"] in ("sum","related","sequence"))
                    timely[rec["policy"]]+=int(t["latency_ms"]<=t["budget_ms"])
                    if t["latency_ms"]>t["budget_ms"]:
                        late+=1
                        self.assertEqual((index,rec["policy"],t["name"]),(2,"chunked","json"))
            for phase in ("cold","warm"):
                for policy in rep.POLICIES:
                    arm=result["phases"][phase]["split/"+policy]
                    self.assertEqual((arm["credited"],arm["correct"],arm["rejected"]),(24,24,0))
                    self.assertEqual(arm["paired_credited_delta"],[0]*8)
                    self.assertEqual(arm["prefix_exercised"],8 if policy in ("prefix","chunked") else 0)
        self.assertEqual((pairs,late),(960,5))
        self.assertEqual(timely,dict(serial=160,batched=160,prefix=160,chunked=155))
