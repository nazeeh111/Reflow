import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research import cpu_replication as rep


class IndependentMixes(unittest.TestCase):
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
