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

    def test_native_panels_match_the_development_libraries_and_retain_errors(self):
        from research import cpu_replication as rep
        base=read("plain-library")[0]["configuration"]
        folder=rep.ROOT/"evidence/mac/native/replication"
        report=rep.verify(folder)
        self.assertEqual(report,controls.strict_json((folder/"report.json").read_bytes()))
        draw=controls.public_rows((folder/"draw.jsonl").read_bytes())
        self.assertEqual((len(draw),len(draw[0]["plan"]["settings"]["exclusions"])),(1430,22))
        self.assertEqual(sum(not r["accepted"] for r in draw[1:]),1427)
        seen=set()
        for i,panel in enumerate(report["panels"],1):
            rows=controls.public_rows((folder/f"panel-{i}.jsonl").read_bytes())
            config=rows[0]["configuration"]
            for field in ("images","binary","weights","runtime_source","harness","probe_source"):
                self.assertEqual(config[field],base[field])
            self.assertEqual((panel["compared"],panel["differences"]),(480,0))
            self.assertEqual(sum(controls.recount(r)["identical"] for r in rows if "integrity" in r),33)
            seen.update(t["prompt"] for row in rows for t in row.get("workload",[]))
            for row in rows:
                for t in row.get("rows",[]):
                    self.assertTrue(row["summary"]["eligible"])
                    self.assertEqual(t["status"],"complete")
                    self.assertLessEqual(t["latency_ms"],t["budget_ms"])
                    missed=i==2 and row["round"]==7 and t["name"]=="sum"
                    if missed:
                        self.assertEqual(t["output"],"6")
                    self.assertEqual(t["correct"],t["name"] not in ("json","code") and not missed)
            for group in panel["results"]["phases"].values():
                for policy in rep.POLICIES:
                    arm=group["split/"+policy]
                    self.assertEqual((arm["correct"],arm["credited"],arm["late"],arm["rejected"]),
                                     (25-i,25-i,0,0))
                    self.assertEqual(arm["paired_bootstrap_95"],[0,0])
                    self.assertEqual(arm["prefix_exercised"],8 if policy in ("prefix","chunked") else 0)
        self.assertEqual(len(seen),31)
        self.assertFalse(report["runtime_gain"])

    def test_configuration_change_also_changes_a_greedy_token(self):
        default=read("default")[1]["checks"]
        modified=read("no-repack")[1]["checks"]
        for branch in (0,1):
            a,b=[d["survivor"][branch][2] for d in (default,modified)]
            self.assertEqual([(v["token"],bytes.fromhex(v["bytes"])) for v in (a,b)],
                             [(26243,b"Rightarrow"),(1318,b"text")])
        pairs=[(a,b) for label in default
               for a,b in zip(default[label][1],modified[label][1],strict=True)]
        self.assertEqual(sum(a["token"]!=b["token"] for a,b in pairs),1)
        self.assertEqual(sum(a["fingerprint"]!=b["fingerprint"] for a,b in pairs),11)
        for r in read("plain-library")[1:4]:
            self.assertEqual(r["checks"],modified)

    def test_hosted_catalog_recounts_greedy_and_full_records_separately(self):
        import json
        root=Path(__file__).resolve().parents[1]/"evidence/mac/native"
        receipt=json.loads((root/"catalog-receipt.json").read_bytes())
        self.assertEqual(receipt["sha256"],"dda767ac8c69c1aca8c4bd81cd24ce4803072cd8e0eb07130467a84fd800d0ae")
        self.assertEqual(controls.cpu.file_hash(root/"catalog.jsonl"),receipt["sha256"])
        rows=read("catalog")
        cfg=rows[0]["configuration"]
        self.assertEqual((cfg["run"],cfg["revision"]),(receipt["run"],receipt["revision"]))
        self.assertEqual((cfg["processor"],cfg["cores"],cfg["system"]),("Apple M1 (Virtual)",3,"26.7.3"))
        self.assertEqual(len(rows),receipt["records"])
        score=controls.grade(rows)
        self.assertEqual(score,json.loads((root/"catalog-summary.json").read_bytes()))
        counts={"qwen3-06b":{"default":11,"plain":6},"qwen35-08b":{"default":6,"plain":8}}
        notices=[]
        for model in controls.MODELS:
            references=[]
            for arm in controls.ARMS:
                subset=[v["control"] for v in rows[1:-1] if (v["model"],v["arm"])==(model,arm)]
                self.assertEqual(subset,[subset[0]]*3)
                checks=subset[0]["checks"]
                references.append([r for left,right in checks.values() for r in right])
                for name in ("prefill","replay","reused"):
                    self.assertEqual(*checks[name])
                expected=counts[model][arm]
                prefix=3 if model=="qwen3-06b" else 0
                self.assertEqual(score["results"][model][arm],
                                 [dict(greedy=11,identical=expected,cleared=True,prefix_tokens=prefix,
                                       passed=expected==11 and prefix==3)]*3)
                notices.append(f"{model} {arm} matched {3 if expected==11 else 0} of 3 controls")
            self.assertTrue(all(a["token"]==b["token"] and a["fingerprint"]!=b["fingerprint"]
                                for a,b in zip(*references,strict=True)))
        self.assertEqual(sorted(notices),receipt["notices"])
        skipped=json.loads((root/"unassigned.json").read_bytes())
        self.assertEqual([v["run"] for v in skipped],[49393708372,49397354127,49404185249])
        self.assertTrue(all(v["capacity_notice"] and not v["assigned"] and v["steps"]==0
                            and v["conclusion"]=="cancelled" for v in skipped))
