from itertools import product
import json
import unittest

from reflow.server import validate
from research import repeat_calls as r


def panel(seed,system="darwin",label="a"):
    cfg=dict(r.SPEC,panel=label,revision="a"*40,system=system,cpus=3 if system=="darwin" else 4,
             worker=r.first.WORKERS[system],device="cpu",desktop=system=="darwin",
             exclusions=r.identity(sorted(r.exclusions())))
    data=[dict(configuration=cfg,id=r.identity(cfg)),dict(seed=seed)]
    jobs=list(r.all_cases(seed,label))
    for when in ("before","after"):
        data.append(dict(start=when,session_hash="1"*64,ready_s=48))
        for i in range(r.ROUNDS+1):
            tasks=[t for t,b in jobs if t["round"]==i and t["phase"]==when]
            if not tasks:
                continue
            for t in tasks:
                ns=t["expected"]
                if len(ns)==2 and t["variant"]=="isolated":
                    ns=ns[:1]
                calls=[dict(n=n,id_hash=r.identity(str(n)),right_function=True) for n in ns]
                row=dict(t,calls=calls,http_status=200,queue_ms=1,elapsed_s=5,error=None)
                data.append(dict(offer=row))
            row=dict(round_end=i,host=dict(min=0,p50=2,p95=4,p99=6,max=85,n=2320),
                     memory=dict(samples=1100,rss=1<<30,max_gap_s=.2,issue=None))
            if cfg["desktop"]:
                row["desktop"]=dict(min=0,p50=2,p95=4,p99=14,max=60,n=2320)
            data.append(row)
        data.append(dict(end=when,stable=True))
    return data


class Confirmation(unittest.TestCase):
    def test_matched_draw_excludes_earlier_values_and_changes_only_instruction_and_salt(self):
        self.assertEqual(len(r.exclusions()),193)
        self.assertEqual(r.identity(sorted(r.exclusions())),"78f0f5c465e03b564d2d02a138fa71a148d2b761a59e6faa3224ab5fd5592532")
        seen=set()
        salts=set()
        for arm in "ab":
            jobs=list(r.cases(742,arm))
            self.assertEqual(len(jobs),288)
            self.assertEqual(jobs,list(r.cases(742,arm)))
            for i in range(0,len(jobs),2):
                pair=jobs[i:i+2]
                h=pair[0][0]
                code=(h["function"],tuple(h["expected"]))
                self.assertNotIn(code,r.exclusions())
                self.assertNotIn((h["api"],code),seen)
                seen.add((h["api"],code))
                for header,body in pair:
                    self.assertEqual(header["request_id"],r.identity(body))
                    self.assertEqual(header["expected"],h["expected"])
                    validate(json.dumps(body).encode(),r.pilot.MODEL,responses=h["api"]=="responses")
                    self.assertNotIn(body["cache_salt"],salts)
                    salts.add(body.pop("cache_salt"))
                a,b=(dict((t["variant"],body) for t,body in pair)[k] for k in r.POLICIES)
                if h["api"]=="chat":
                    self.assertEqual(b["messages"].pop(0),dict(role="system",content=r.SPEC["instruction"]))
                else:
                    self.assertEqual(b.pop("system" if h["api"]=="messages" else "instructions"),r.SPEC["instruction"])
                self.assertEqual(a,b)
        self.assertEqual(len(seen),288)

    def test_exact_interval_matches_enumeration(self):
        for changes in ([0,3,0,3,0,0],[2,2,-1,5],[1,2,3,0,0]):
            n=len(changes)
            values=sorted(sum(seq)/n for seq in product(changes,repeat=n))
            self.assertEqual(r.exact_interval(changes),[values[(len(values)*k-1)//80] for k in (1,79)])

    def test_timer_coverage_uses_observed_ranks(self):
        sample=dict(n=200,min=0,p50=1,p95=2,p99=4,max=100)
        self.assertFalse(r.covered(sample,24))
        self.assertTrue(r.covered(sample,10))
        self.assertFalse(r.covered(dict(sample,n=2),.01))

    def test_require_both_clocks_and_all_original_offers(self):
        ledger=panel(222)
        self.assertEqual(len(ledger),331)
        summary=r.grade(ledger)
        self.assertTrue(summary["panel_pass"])
        self.assertTrue(summary["quality_pass"])
        self.assertEqual(summary["groups"]["transfer"]["arms"]["repeat"]["correct"],12)
        self.assertFalse(summary["serving_gain"])
        self.assertEqual(summary["groups"]["2"]["paired_97_5_exact"],[6,6])
        obs=next(row for row in ledger if "host" in row)
        for k in ("desktop","host"):
            obs[k]["p99"]=50.01
            result=r.grade(ledger)
            self.assertFalse(result["panel_pass"])
            self.assertTrue(result["quality_pass"])
            self.assertEqual(result["groups"]["all"]["arms"]["repeat"]["credit"],132)
            obs[k]["p99"]=50
        obs["memory"]["rss"]=4<<30
        self.assertFalse(r.grade(ledger)["quality_pass"])
        ledger.pop(4)
        with self.assertRaises(ValueError):
            r.grade(ledger)
        with self.assertRaises(ValueError):
            r.compare([panel(5),panel(5,label="b"),panel(5,"win32"),panel(6,"win32","b")])

    def test_no_promotion_without_replication_and_no_lost_answer(self):
        sets=[panel(7,system,arm) for system in ("win32","darwin") for arm in "ab"]
        for seq in sets:
            next(r for r in seq if "host" in r)["host"]["p99"]=80
        summary=r.compare(sets)
        self.assertFalse(summary["compatibility_candidate"])
        self.assertTrue(all(v==dict(credited=False,quality=True) for v in summary["systems"].values()))
        offer=next(row["offer"] for row in sets[-1] if "offer" in row and
                   len(row["offer"]["expected"])==1 and row["offer"]["variant"]=="repeat")
        offer["calls"][0]["right_function"]=False
        self.assertFalse(r.grade(sets[-1])["quality_pass"])

    def test_invalid_measurement_or_transport_can_never_qualify(self):
        for problem in ("memory","host","desktop","drop","extra"):
            ledger=panel(9)
            obs=next(row for row in ledger if "memory" in row)
            if problem in ("memory","host","desktop"):
                obs[problem]["samples" if problem=="memory" else "n"]=200
                verdict=r.grade(ledger)
                self.assertFalse(verdict["quality_pass"])
                self.assertEqual(verdict["invalid_rounds"],[0])
                self.assertEqual(verdict["groups"]["all"]["arms"]["repeat"]["credit"],132)
                continue
            seq=[row["offer"] for row in ledger if "offer" in row and len(row["offer"]["expected"])==2]
            base,treated=sorted(seq[:2],key=lambda x:x["variant"])
            if problem=="drop":
                base.update(http_status=429,error="Rejected")
            else:
                treated["calls"].append(dict(treated["calls"][1],id_hash="e"*64))
            verdict=r.grade(ledger)
            self.assertFalse(verdict["panel_pass"])
            self.assertFalse(verdict["quality_pass"])
            if problem=="extra":
                self.assertEqual(verdict["groups"]["all"]["lost"],0)
                self.assertEqual(len(verdict["changed_or_invalid_failures"]),1)

    def test_transfer_is_new_unsalted_and_cannot_hide_loss(self):
        seq=list(r.all_cases(742,"b"))[288:]
        self.assertEqual(len(seq),24)
        self.assertEqual(len({t["parameter"] for t,_ in seq}),4)
        for t,body in seq:
            self.assertNotIn("cache_salt",body)
            self.assertEqual(t["request_id"],r.identity(body))
            self.assertIn(t["parameter"],json.dumps(body))
            validate(json.dumps(body).encode(),r.pilot.MODEL,responses=t["api"]=="responses")
        ledger=panel(742,label="b")
        one=next(t["offer"] for t in ledger if t.get("offer",{}).get("parameter")=="part_id"
                 and t["offer"]["variant"]=="repeat")
        one["calls"].clear()
        result=r.grade(ledger)
        self.assertFalse(result["panel_pass"])
        self.assertFalse(result["quality_pass"])
        self.assertEqual(result["groups"]["transfer"]["lost"],1)
        self.assertEqual(result["groups"]["all"]["lost"],0)

    def test_published_draw_installer_controls_and_quality_decision(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]/"evidence"
        links=r.strict_json((root/"runs.json").read_bytes())
        draw=r.strict_json((root/"qualification"/"repeat-draw.json").read_bytes())
        self.assertEqual((draw["run"],draw["draw_job"],draw["seed"]),
                         (49242408989,151491890267,3873129941932654358))
        expected={"mac-a":(36,69,12),"mac-b":(42,72,12),
                  "windows-a":(30,69,12),"windows-b":(24,72,9)}
        panels=[]
        for name,(plain,hint,other) in expected.items():
            mac=name.startswith("mac")
            filename="serving/repeat-"+name+".jsonl"
            source=root/filename
            receipt=links[filename]
            self.assertEqual(receipt["run"],draw["run"])
            self.assertEqual(receipt["revision"],draw["revision"])
            self.assertEqual(r.file_hash(source),receipt["sha256"])
            self.assertEqual(receipt["outcome"],"failure")
            records=list(map(r.strict_json,source.read_bytes().splitlines()))
            panels.append(records)
            self.assertEqual(records[1],{"seed":draw["seed"]})
            self.assertEqual(len(records),331)
            self.assertEqual(records[0]["configuration"]["revision"],draw["revision"])
            summary=r.grade(records)
            published=r.strict_json(source.with_name(source.stem+"-summary.json").read_bytes())
            self.assertEqual(summary,published)
            self.assertTrue(summary["quality_pass"])
            self.assertEqual(summary["panel_pass"],not mac)
            self.assertEqual(summary["invalid_rounds"],[])
            self.assertEqual(summary["changed_or_invalid_failures"],[])
            rounds=[row for row in records if "host" in row]
            self.assertEqual(len(rounds),13)
            self.assertTrue(all((row["host"]["p99"]>50)==mac for row in rounds))
            if mac:
                self.assertTrue(all(row["desktop"]["p99"]>50 for row in rounds))
            for length,values in {"1":(36,36),"2":(plain,hint),"3":(36,36),"transfer":(other,12)}.items():
                group=summary["groups"][length]
                self.assertEqual((group["lost"],group["lost_credit"]),(0,0))
                for arm,correct in zip(r.POLICIES,values):
                    data=group["arms"][arm]
                    self.assertEqual((data["correct"],data["credit"]),(correct,0 if mac else correct))
                    self.assertEqual(data["late"]+data["rejected"]+data["incomplete"],0)
            old=draw["original_installer_observations"][str(receipt["job"])]
            self.assertEqual(sum(s.startswith("Installed pass ") for s in old),45 if mac else 9)
            self.assertEqual(sum(s.startswith("Installed interruption ") for s in old),6)
            self.assertEqual(sum(s.count("second lookup missing") for s in old),3)
            self.assertIn(records[0]["configuration"]["worker"],old[-1])
        result=r.compare(panels)
        self.assertEqual(result,draw["decision"])
        self.assertTrue(result["compatibility_candidate"])
        self.assertFalse(result["serving_gain"])

    def test_id_failures_block_both_decisions_even_if_a_call_was_missing(self):
        for case in ("omission","invalid","both","baseline","transfer","argument"):
            data=panel(17,"win32")
            offers=[x["offer"] for x in data if "offer" in x]
            group=12 if case=="transfer" else 0
            triple=[r for r in offers if r["round"]==group and len(r["expected"])==3][:2]
            old=next(r for r in offers if r["round"]==group and len(r["expected"])==2
                     and r["variant"]=="isolated")
            if case=="omission":
                del old["calls"][0]["id_hash"]
            if case=="invalid":
                old["calls"][0]["id_hash"]="unverified"
            if case in ("both","transfer"):
                for row in triple:
                    row["calls"][1]["id_hash"]=row["calls"][0]["id_hash"]
            if case=="baseline":
                old["calls"].append(dict(old["calls"][0],n=old["expected"][1]))
            if case=="argument":
                old["calls"][0]["n"]=True
            report=r.grade(data)
            self.assertFalse(report["panel_pass"],case)
            self.assertFalse(report["quality_pass"],case)
            self.assertEqual(report["invalid_rounds"],[group],case)
