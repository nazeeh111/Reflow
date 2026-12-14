import copy
import json
from pathlib import Path
import tempfile
import unittest

from reflow.guidance import repeat_turn
from reflow.server import validate
from research import host_calls as h
from tests.test_release import records


def example(panel,seed=37191):
    cfg=dict(h.SPEC,worker=h.linux.WORKERS["linux"],device="cpu",panel=panel,run=42,attempt=1,
             hardware=h.TARGET if panel<=2 else "control",cpus=4,available=4,revision="5"*40,
             exclusions=h.identity(sorted(h.exclusions())))
    data=[dict(configuration=cfg,id=h.identity(cfg)),dict(seed=seed)]
    integrity=records()["qwen35-08b/magnitude"]["integrity"]
    def response(t,miss):
        ns=t["expected"][:1] if miss else t["expected"]
        calls=[dict(n=n,right_function=True,id_hash=h.identity(str(n))) for n in ns]
        return dict(t,calls=calls,http_status=200,error=None,
                    queue_ms=None if t.get("route")=="worker" else .3,elapsed_s=1.)
    tasks=list(h.jobs(seed,panel))
    for when in ("before","after"):
        if when=="after":
            data.append(dict(interruptions=integrity))
        data.append(dict(start=when,session_hash=h.identity(panel),ready_s=30))
        for i in range(13):
            items=[c for c,b in tasks if c["round"]==i and c["phase"]==when]
            if not items:
                continue
            for case in items:
                miss=cfg["hardware"]==h.TARGET and case["variant"]=="isolated" and len(case["expected"])==2
                data.append(dict(offer=response(case,miss)))
            data.append(dict(round_end=i,host=dict(n=480,min=0,p50=1,p95=2,p99=4,max=8),
                             memory=dict(samples=240,rss=1<<30,max_gap_s=.12,issue=None)))
        data.append(dict(end=when,stable=True))
    data.extend([dict(panel_s=380.),dict(probe=30.)])
    for after in (False,True):
        if after:
            data.append(dict(probe_interruptions=copy.deepcopy(integrity)))
        for case,body in h.guards(seed,panel,after):
            data.append(dict(guard=response(case,False),correct=True))
    data.append(dict(probe_s=225.,verified_end=True))
    return data


def manifest(sets):
    # Reuse original failed and successful observation shapes for synthetic tests.
    prior=json.loads((h.repeat.ROOT/"qualification/linux-startup.json").read_bytes())
    jobs=[]
    for d in sets:
        cfg=d[0]["configuration"]
        j=copy.deepcopy(prior[0 if cfg["hardware"]==h.TARGET else 2])
        j["cpu"]["cpu"]=cfg["hardware"]
        j["observations"]=["Installed CPU "+json.dumps(j["cpu"]) if line.startswith("Installed CPU ")
                           else line for line in j["observations"]]
        j.update(run=42,id=100+cfg["panel"],revision=cfg["revision"],assignment=cfg["panel"],
                 ledger_sha256=h.record_digest(d),installer_checked=True,
                 assigned=dict(cpus=4,available=4,cpu=[cfg["hardware"]]))
        jobs.append(j)
    return dict(draw=99,jobs=jobs,revision="5"*40,run=42,attempt=1,installer=h.SPEC["installer"],
                seed=str(sets[0][1]["seed"]))


def synthetic_compare(sets,meta):
    receipts={"serving/host-calls-"+"abcdef"[j["assignment"]-1]+".jsonl":
        dict(job=j["id"],run=j["run"],revision=j["revision"],artifact="host-calls.jsonl",
             records=480,outcome=j["conclusion"],sha256=j["ledger_sha256"])
        for j in manifest(sets)["jobs"]}
    return h.compare(sets,meta,receipts=receipts)


class HostCalls(unittest.TestCase):
    def test_all_six_frozen_models_jobs_and_attempted_rounds(self):
        root=h.repeat.ROOT
        original=json.loads((root/"qualification/linux-panels.json").read_bytes())
        paths=[root/f"serving/host-calls-{letter}.jsonl" for letter in "abcdef"]
        rows=[list(map(h.strict_json,file.read_bytes().splitlines())) for file in paths]
        self.assertEqual(h.compare(rows,original),dict(hosts=6,target_hosts=2,distinct_tasks=312,
                                        eligible_target=True,general_linux=False,serving_gain=False))
        scores=[]
        for data,file in zip(rows,paths):
            result=h.grade(data)
            self.assertEqual(result,json.loads(file.with_name(file.stem+"-summary.json").read_bytes()))
            group=result["groups"]["2"]["arms"]
            scores.append((group["isolated"]["correct"],group["repeat"]["correct"]))
        self.assertEqual(scores,[(36,39),(33,45),(36,36),(18,39),(15,36),(30,42)])
        for fault in ("swap","weight","passes","boundary","missing","duplicates"):
            m=copy.deepcopy(original)
            a,b=m["jobs"][3:5]
            lines=a["observations"]
            if fault=="swap":
                a["id"],b["id"]=b["id"],a["id"]
            elif fault=="weight":
                lines[:]=[x.replace(h.SPEC["weights"],"a"*64) for x in lines]
            elif fault=="passes":
                lines[:]=[x for x in lines if not x.startswith("Installed pass ")]
            elif fault=="boundary":
                index=next(i for i,x in enumerate(lines) if x.startswith("Installed interruption "))
                lines[index]="Installed interruption unknown"
            elif fault=="missing":
                lines[:]=[x.replace("second lookup missing","unconfirmed") for x in lines]
            else:
                i,j=[i for i,x in enumerate(lines) if x.startswith("Installed pass ")][:2]
                lines[i]=lines[j]
            with self.assertRaises(ValueError,msg=fault):
                h.verify_jobs(rows,m)

    def test_arms_are_same_transformation_and_all_inputs_are_distinct(self):
        seen=set()
        for panel in h.HOSTS:
            items=list(h.jobs(8134,panel))
            self.assertEqual(len(items),312)
            for i in range(0,len(items),2):
                task=items[i][0]
                key=task["function"],tuple(task["expected"])
                self.assertNotIn(key,h.exclusions())
                self.assertNotIn((key,task["api"]),seen)
                seen.add((key,task["api"]))
                pair={t["variant"]:b for t,b in items[i:i+2]}
                for t,b in items[i:i+2]:
                    self.assertEqual(h.identity(b),t["request_id"])
                    validate(json.dumps(b).encode(),h.MODEL,responses=t["api"]=="responses")
                    self.assertEqual("cache_salt" in b,t["round"]<12)
                    b.pop("cache_salt",None)
                self.assertEqual(repeat_turn(h.PATHS[task["api"]],pair["isolated"]),pair["repeat"])
            for after in (True,False):
                items=list(h.guards(8134,panel,after))
                self.assertEqual(len(items),72)
                self.assertEqual(sum(t["hint"] for t,b in items),36)
                self.assertEqual(sum(t["route"]=="worker" for t,b in items),36)
                for t,b in items:
                    self.assertEqual(t["request_id"],h.identity(b))
                    validate(json.dumps(b).encode(),h.MODEL,responses=t["api"]=="responses")
        self.assertEqual(len(seen),936)

    def test_panel_requires_two_independent_hosts_and_unmodified_input(self):
        sets=list(map(example,h.HOSTS))
        self.assertEqual(synthetic_compare(sets,manifest(sets)),dict(hosts=6,target_hosts=2,distinct_tasks=312,
                                             eligible_target=True,general_linux=False,serving_gain=False))
        with self.assertRaises(ValueError):
            synthetic_compare(sets[1:]+[sets[1]],manifest(sets))
        for change in (lambda m:m["jobs"][1].update(id=101),lambda m:m.update(attempt=2),
                       lambda m:m["jobs"][0].update(installer_checked=False),
                       lambda m:m["jobs"][1].update(ledger_sha256="a"*64),
                       lambda m:m["jobs"][4].update(run=51),lambda m:m.update(seed="21"),
                       lambda m:m["jobs"][0].update(stages=["failure","failure"])):
            meta=manifest(sets)
            change(meta)
            with self.assertRaises(ValueError):
                synthetic_compare(sets,meta)
        same=copy.deepcopy(sets)
        for d in same:
            for r in d:
                if "session_hash" in r:
                    r["session_hash"]="a"*64
        with self.assertRaises(ValueError):
            synthetic_compare(same,manifest(same))
        cfg=sets[1][0]["configuration"]
        cfg["hardware"]="another CPU"
        sets[1][0]["id"]=h.identity(cfg)
        self.assertFalse(h.grade(sets[1])["qualified"])
        self.assertFalse(synthetic_compare(sets,manifest(sets))["eligible_target"])

    def test_transport_sampler_impossible_clock_and_control_loss_block_selection(self):
        sets=list(map(example,h.HOSTS))
        for problem in ("429","rss","timer","transfer"):
            hosts=copy.deepcopy(sets)
            sample=hosts[2]
            if problem=="429":
                sample[3]["offer"].update(http_status=429,error="ValueError",calls=[])
            elif problem=="rss":
                sample[27]["memory"]["issue"]="sampling failed"
            elif problem=="timer":
                hosts[0][27]["host"].update(n=200,max=100)
            else:
                next(x["offer"] for x in sample if "offer" in x and x["offer"]["round"]==12
                     and x["offer"]["variant"]=="repeat")["calls"].pop()
            self.assertFalse(synthetic_compare(hosts,manifest(hosts))["eligible_target"],problem)

    def test_known_failures_can_veto_and_cannot_add_credit(self):
        data=example(2)
        self.assertEqual(len(data),480)
        good=h.grade(data)
        row=next(r for r in data if "guard" in r and r["guard"]["hint"] and r["guard"]["expected"]==[4,7])
        row["guard"]["calls"].pop()
        row["correct"]=False
        bad=h.grade(data)
        self.assertEqual(bad["groups"],good["groups"])
        self.assertFalse(bad["qualified"])
        self.assertEqual(bad["probe_outcomes"]["repeat"]["missing_second"],1)
        self.assertFalse(h.grade(example(3))["qualified"])

    def test_preserve_interruption_queue_and_timing_boundaries(self):
        for alter in (lambda x:x[154]["interruptions"]["rows"].pop(),
                      lambda x:x[406]["probe_interruptions"]["rows"][0]["observed"].update(prefill=800),
                      lambda x:x[3]["offer"].update(queue_ms=1010),
                      lambda x:x[332].update(panel_s=21),lambda x:x[-1].update(probe_s=21),
                      lambda x:x[-1].update(verified_end=False),lambda x:x[6]["offer"].update(request_id="8"*64)):
            d=example(2)
            alter(d)
            with self.assertRaises(ValueError):
                h.grade(d)

    def test_workflow_output_can_be_reconstructed(self):
        from io import StringIO
        from tools.report import render
        with tempfile.TemporaryDirectory() as root:
            d=example(6)
            path=Path(root)/"host-calls.jsonl"
            path.write_bytes(b"".join(json.dumps(r).encode()+b"\n" for r in d))
            s=StringIO()
            render(path.parent,s)
            self.assertIn("END_LEDGER host-calls.jsonl 480",s.getvalue())
