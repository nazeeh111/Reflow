"""Check infeasible published medians, membership and all sensitivity denominators."""
import json
import unittest

from research.sensitivity import DIR, ARMS, PAIRS, lower_bounds, timing_grid, verified


class TimingLimits(unittest.TestCase):
    def test_every_original_step_obeys_the_gap_floor(self):
        with (DIR/"replays.jsonl").open("rb") as stream:
            envelope=json.loads(next(stream))["frozen"]
            costs={c["name"]:c for c in envelope["scenarios"]}
            n=0
            for record in map(json.loads,stream):
                if "case" not in record:
                    continue
                limits=costs[record["case"]]
                for phase in ("cold","warm"):
                    run=record[phase]
                    bound=limits["eager"] if not run["replay"] else min(limits["eager"],limits["replay"])
                    self.assertGreaterEqual(min(map(int,run["gaps"])),bound)
                    n+=1
        self.assertEqual(n,3200)
        rows=lower_bounds()
        self.assertEqual(len(rows),6)
        self.assertEqual([(r["rung"],r["traffic"]) for r in rows if r["below_even_with_rounding"]],
                         [(6,"random"),(7,"random"),(7,"shared"),(8,"random")])

    def test_perturbed_phases_preserve_offers_and_baseline(self):
        receipt,cfg,_=verified()
        data=json.loads((DIR/"sensitivity.json").read_bytes())
        self.assertFalse(data["hardware_measurement"])
        self.assertTrue(data["simulated"])
        self.assertEqual((data["original_ledger"],data["additional_independent_streams"]),(receipt["sha256"],0))
        self.assertEqual(data["gaps"],lower_bounds())
        self.assertEqual(timing_grid(),[(9400,6700),(8700,6500),(8700,6900),(9900,6500),(9900,6900)])
        self.assertEqual([(e["eager_us"],e["replay_us"]) for e in data["replays"]],timing_grid())
        reference=json.loads((DIR/"summary.json").read_bytes())["cases"]
        for i,case in enumerate(data["replays"]):
            for arm,role in zip(case["arms"],ARMS,strict=True):
                scenario,name=role
                self.assertEqual((arm["case"],arm["policy"]),role)
                self.assertEqual(arm["setting"],reference[scenario]["settings"].get(name,cfg["probes"].get(name)))
                self.assertRegex(arm["series_sha256"],r"^[0-9a-f]{64}$")
                for phase in ("cold","warm"):
                    v=arm["phases"][phase]
                    self.assertEqual((v["offered"],v["cancel_checks"]),(992,32))
                    self.assertEqual(v["offered"],v["rejected"]+v["invalid"]+v["valid"])
                    self.assertLessEqual(v["credit"],v["valid"])
                    self.assertEqual(v["returned"],v["return_events"]*336*1048576)
                    if scenario=="pinned":
                        self.assertEqual(v["return_events"],0)
                    if i==0:
                        base=reference[scenario]["phases"][phase][name]
                        for k in ("offered","credit","rejected","tokens","release_us","returned","capture_us"):
                            self.assertEqual(v[k],base[k])
                        self.assertEqual(v["return_events"],32 if phase=="warm" and role==("tight","large_adaptive") else 0)
            for phase in ("cold","warm"):
                pairs=case["comparisons"][phase]
                self.assertEqual(len(pairs),len(PAIRS))
                for a,b in PAIRS:
                    diff=pairs[f"{a}_to_{b}"]
                    left,right=(case["arms"][j]["phases"][phase] for j in (a,b))
                    self.assertEqual(right["credit"]-left["credit"],diff["gained"]-diff["lost"])
                    self.assertEqual(diff["mean"]*32,diff["gained"]-diff["lost"])
                    self.assertEqual(sum(sum(p["delta"]) for p in diff["panels"])*2,
                                     diff["gained"]-diff["lost"])

    def test_published_counts_use_the_reconstructed_arms(self):
        report=(DIR.parents[1]/"docs/simulation.md").read_text(encoding="utf-8")
        for i,row in enumerate(json.loads((DIR/"sensitivity.json").read_bytes())["replays"]):
            timing=f'{row["eager_us"]/1000:.1f} / {row["replay_us"]/1000:.1f}'
            cells=[timing+(" original" if i==0 else "")]
            for arm in row["arms"]:
                cells.append(" / ".join(str(arm["phases"][p]["credit"]) for p in ("cold","warm")))
            self.assertIn("| "+" | ".join(cells)+" |",report)
