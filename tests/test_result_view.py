"""Audit the independent, script-free report using the distributed bytes."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unittest

from tools.result_view import CASES, POLICIES, render

ROOT = Path(__file__).resolve().parents[1]/"evidence"


class Reader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.choices, self.labels = [], {}, []
        self.tables, self.images = {}, []
        self.text = []

    def handle_starttag(self,tag,attrs):
        attr = dict(attrs)
        if tag=="input":
            assert attr["type"]=="radio" and attr["id"] not in self.choices
            self.choices[attr["id"]] = (attr["name"], "checked" in attr, tuple(self.stack))
        if tag=="label":
            self.labels.append(attr["for"])
        if attr.get("class")=="panels":
            self.container = tuple(self.stack)
        if tag=="table":
            label=attr["aria-label"]
            assert label not in self.tables
            self.table = self.tables[label] = []
        if tag=="tr":
            self.row = []
            self.table.append(self.row)
        if tag in ("td","th"):
            self.text = []
        if attr.get("role")=="img":
            self.images.append((attr["aria-label"],[]))
        if tag=="i" and "style" in attr:
            self.images[-1][1].append(int(re.fullmatch(r"flex:(\d+) 0 0",attr["style"])[1]))
        if tag not in ("meta","input"):
            self.stack.append((tag,attr.get("class")))

    def handle_data(self,text):
        self.text.append(text)

    def handle_endtag(self,tag):
        if tag in ("td","th"):
            self.row.append("".join(self.text))
        if self.stack.pop()[0]!=tag:
            raise ValueError("incorrect nesting")


class OfflineReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (ROOT/"simulation/results.html").read_text(encoding="utf-8")
        cls.data = json.loads((ROOT/"simulation/summary.json").read_bytes())
        cls.report = Reader()
        cls.report.feed(cls.page)
        cls.report.close()

    def test_no_network_or_script_and_all_states_selectable(self):
        self.assertEqual(self.page,render())
        self.assertNotIn("@@",self.page)
        self.assertLess(len(self.page.encode()),1024*1024)
        self.assertIn("default-src 'none'; script-src 'none'",self.page)
        self.assertNotRegex(self.page,r"(?i)\b(src|href|action|on\w+)\s*=|https?://|url\(|<script|<iframe|@import")
        self.assertIn(self.data["ledger"],self.page)
        self.assertFalse(self.report.stack)
        self.assertEqual(set(CASES),set(self.data["cases"]))
        self.assertEqual(len(self.report.tables),44)
        self.assertEqual(len(self.report.choices),8)
        self.assertCountEqual(self.report.choices.keys(),self.report.labels)
        for key in (*CASES,"cold","warm"):
            group,checked,parent=self.report.choices["pick-"+key]
            self.assertEqual(group,"scenario" if key in CASES else "phase")
            self.assertEqual(checked,key in ("reference","warm"))
            self.assertEqual(parent,self.report.container)
            self.assertEqual(self.page.count(f"#pick-{key}:checked ~ .panels .{key}"+"{display:block}"),1)
            if key in CASES:
                self.assertEqual(self.page.count(f'class="condition {key}"'),1)
            else:
                self.assertEqual(self.page.count(f'class="phase {key}"'),6)

    def test_every_bar_time_and_denominator(self):
        self.assertEqual(len(self.report.images),84)
        bars=iter(self.report.images)
        for key,(name,_) in CASES.items():
            for phase in ("cold","warm"):
                label=f"{name}, {phase}"
                data=self.data["cases"][key]["phases"][phase]
                tbl=self.report.tables["Simulated task outcomes, "+label]
                config=self.report.tables["Selected policies and operation costs, "+label]
                self.assertEqual(len(tbl),8)
                self.assertEqual(len(config),8)
                for i,(policy,display) in enumerate(POLICIES.items(),start=1):
                    text,parts=next(bars)
                    obs=data[policy]
                    a,b,c=parts
                    self.assertEqual((a,b,c),(obs["credit"],obs["offered"]-obs["credit"]-obs["rejected"],
                                                obs["rejected"]))
                    self.assertEqual(a+b+c,992)
                    self.assertEqual(text,f"{a} on time, {b} other completions, {c} rejected")
                    self.assertEqual(tbl[i][:4],[display,"",str(a),str(c)])
                    for cell,field in ((tbl[i][4],"p95_ms"),(tbl[i][5],"queue_p95_ms"),
                                       (config[i][5],"tokens_s"),(config[i][6],"first_p95_ms")):
                        self.assertEqual(float(cell.removesuffix(" ms").replace(",","")),round(obs[field],2))
                    self.assertEqual(int(tbl[i][-1].replace(",",""))*1048576,obs["peak_bytes"])
                if key in ("tight","pinned"):
                    probes=self.report.tables["Memory return probes, "+label]
                    self.assertEqual([int(row[1]) for row in probes[1:]],
                                     [data[k]["credit"] for k in ("large_off","large_adaptive","small_off","small_adaptive")])
                    self.assertEqual(int(probes[2][-1].replace(",","")),10752 if key=="tight" and phase=="warm" else 0)
        cpu=self.report.tables["Recorded CPU warm bursts"]
        self.assertEqual(cpu[1][1:],["28/48","43/48","15.31 s","9.53 s","[+2.17, +2.83]"])
        self.assertEqual(cpu[2][1:],["27/48","38/48","16.01 s","8.23 s","[+1.33, +2.33]"])

    def test_every_prefill_count_comes_from_raw_responses(self):
        self.check_steps("Measured CPU prefill limits","prefill",(128,256,512))
        self.check_steps("Intermediate CPU prefill comparison","intermediate",(256,384,512))

    def check_steps(self,title,source,steps):
        import math
        seen=self.report.tables[title]
        self.assertEqual(len(seen),13)
        lines=iter(seen[1:])
        for label in "ab":
            d=list(map(json.loads,(ROOT/"serving"/(source+"-"+label+".jsonl")).read_bytes().splitlines()))
            for mode in ("unsampled","reflow"):
                for step in steps:
                    phases=[p for t in d if t.get("mode")==mode and t["trial"]["settings"]["prefill"]==step
                            for p in t["trial"]["phases"]]
                    by=[[r for p in phases if p["phase"]==name for r in p["rows"]] for name in ("cold","warm")]
                    record=next(lines)
                    self.assertEqual(record[0],label.upper()+" · "+("Stock" if mode=="unsampled" else "Reflow"))
                    self.assertEqual(int(record[1]),step)
                    self.assertEqual(int(record[2]),sum(r["correct"] for group in by for r in group))
                    for i,group in enumerate(by):
                        self.assertEqual(len(group),48)
                        self.assertEqual(int(record[i+3]),sum(r["correct"] and r["e2e_ms"]<=r["budget_ms"] for r in group))
                        self.assertEqual(float(record[i+5]),round(sorted(r["e2e_ms"] for r in group)[math.ceil(.95*48)-1]/1000,2))

    def test_disconnected_planner_and_handler_tables(self):
        original=self.report.tables["Disconnected planner runs"]
        self.assertEqual(len(original),3)
        for row,name in zip(original[1:],("codex-project","planner-recheck"),strict=True):
            raw=list(map(json.loads,(ROOT/"agent"/(name+".jsonl")).read_bytes().splitlines()))
            self.assertEqual(float(row[1]),round(raw[1]["ready_s"],2))
            clocks=[r["reading"]["elapsed_s"] for r in raw if "attempt" in r]
            self.assertEqual(list(map(float,row[2:5])),[round(v,2) for v in clocks])
            self.assertEqual(list(map(int,row[5:])),[3,sum(a<=b for a,b in zip(clocks,[90,60,60]))])
        steps=self.report.tables["Planner tasks by prefill limit"][1:]
        by_name={row[0]:row[1:] for row in steps}
        for label in "ab":
            raw=list(map(json.loads,(ROOT/"agent"/("codex-steps-"+label+".jsonl")).read_bytes().splitlines()))
            if "stopped" in raw[-1]:
                self.assertIn(label.upper()+" · stopped",by_name)
                continue
            for step in (256,512):
                stats=by_name[label.upper()+" · "+str(step)]
                tasks=[r for r in raw if "task" in r and r["task"][1]==step]
                self.assertEqual(len(tasks),18)
                self.assertEqual(float(stats[5]),round(max(r["reading"]["elapsed_s"] for r in tasks),2))
                self.assertEqual(float(stats[6]),round(max(r["reading"]["peak_rss"] for r in tasks)/(1<<30),2))
        observed=self.report.tables["Repeated handler calls with and without reuse"][1:]
        raw=list(map(json.loads,(ROOT/"mac/native/route-cache.jsonl").read_bytes().splitlines()))
        for row,(mode,reuse) in zip(observed,[(m,r) for m in ("default","plain") for r in (False,True)],strict=True):
            pairs=[r for r in raw if "case" in r and r["case"]["setting"]==mode and r["case"]["reuse"] is reuse]
            self.assertEqual(len(pairs),9)
            self.assertEqual([int(row[i+1]) for i in (0,1)],[sum(p["answers"][i]["correct"] for p in pairs) for i in (0,1)])
            self.assertEqual(int(row[4]),sum(a["elapsed_s"]>90 for p in pairs for a in p["answers"]))
            self.assertEqual(int(row[5]),sorted(r["worker"][1]["prompt"] for r in pairs)[4])
            self.assertEqual(float(row[6]),round(max(r["answers"][1]["elapsed_s"] for r in pairs),2))

    def test_controlled_tasks_and_matches(self):
        self.check_turns("codex-greedy","Planner tasks with explicit sampling","Paired planner inputs and worker usage")
        self.check_turns("codex-matched","Planner tasks after tool formatting","Two-turn input and usage checks")

    def check_turns(self,study,first_caption,second_caption):
        outcomes={row[0]:row[1:] for row in self.report.tables[first_caption][1:]}
        matches={row[0]:row[1:] for row in self.report.tables[second_caption][1:]}
        from research.greedy import valid_call
        from research import agent_steps as steps
        for label in "ab":
            rows=list(map(json.loads,(ROOT/"agent"/(study+"-"+label+".jsonl")).read_bytes().splitlines()))
            if "stopped" in rows[-1]:
                self.assertIn(label.upper()+" · stopped",outcomes)
                continue
            paired={}
            report=steps.score(rows)
            for cap in (256,512):
                tasks=[r for r in rows if "task" in r and r["task"][1]==cap]
                for task in tasks:
                    i,_,k=task["task"]
                    paired.setdefault((i,k),{})[cap]=task["calls"]
                visible=outcomes[label.upper()+" · "+str(cap)]
                counts=report["metrics"][str(cap)]
                self.assertEqual(list(map(int,visible[:6])),
                                 [counts[k] for k in ("correct","eligible","first","warm","credit","late")])
                calls=[c for task in tasks for c in task["calls"]]
                self.assertEqual(visible[6],f"{sum(map(valid_call,calls))} / {len(calls)}")
            expected=[]
            for keys,first in ((("client_hash",),True),(("input_hash","tools_hash"),True),(("wire",),True),
                               (("input_tokens","cached_tokens"),True),(("wire",),False),
                               (("input_tokens","output_tokens","cached_tokens"),False)):
                n=0
                for pair in paired.values():
                    a,b=(pair[k][:1] if first else pair[k] for k in (256,512))
                    if not a or len(a)!=len(b) or not all(map(valid_call,a+b)):
                        continue
                    n+=all(x[key]==y[key] for x,y in zip(a,b,strict=True) for key in keys)
                expected.append(n)
            self.assertEqual(list(map(int,matches[label.upper()])),expected)

    def test_recount_measured_tables_separately(self):
        from collections import Counter
        import math
        totals=self.report.tables["CPU arrivals by worker"]
        details=self.report.tables["CPU matching and latency"]
        tasks=self.report.tables["Disconnected agent tasks"]
        self.assertEqual((len(totals),len(details),len(tasks)),(7,9,5))
        for tag in "ab":
            raw=(ROOT/"serving"/("sampling-"+tag+".jsonl")).read_bytes()
            observed=list(map(json.loads,raw.splitlines()))
            for offset,mode in enumerate(("default","unsampled","reflow")):
                trials=[r for r in observed if r.get("mode")==mode]
                counts=Counter()
                for trial in trials:
                    for phase in trial["trial"]["phases"]:
                        for row in phase["rows"]:
                            late=row["e2e_ms"]>row["budget_ms"]
                            counts.update(correct=row["correct"],late=late,rejected=row["status"]=="rejected",
                                          credit=row["correct"] and not late)
                output=totals[1+3*"ab".index(tag)+offset]
                self.assertEqual([int(n.split("/")[0]) for n in output[1:5]],
                                 [counts[k] for k in ("correct","late","rejected","credit")])
                if mode=="default":
                    continue
                for i in range(4):
                    index=1+4*"ab".index(tag)+i
                    runs=[r["trial"]["phases"][i%2] for r in trials if r["reuse"]==bool(i//2)]
                    self.assertEqual(sum(r["credited"] for r in runs),int(details[index][offset]))
                    times=sorted(t["e2e_ms"] for r in runs for t in r["rows"])
                    self.assertEqual(float(details[index][3+offset]),round(times[math.ceil(.95*len(times))-1]/1000,2))
        self.assertEqual([r[1] for r in tasks[1:]],["5/8","5/8","5/8","6/8"])
        self.assertEqual(sum(int(r[2]) for r in tasks[1:]),11)
        self.assertIn("3 of 3 on time",self.page)

    def test_corrected_allocator_and_native_measurements(self):
        import math
        self.assertIn("184 of 3,200 phases",self.page)
        self.assertIn("512 simulated histories",self.page)
        self.assertIn("111 histories",self.page)
        series=self.report.tables["Native Apple CPU replay"]
        self.assertEqual(len(series),17)
        rows=iter(series[1:])
        for index in (1,2):
            path=ROOT/f"mac/native/replication/panel-{index}.jsonl"
            records=list(map(json.loads,path.read_bytes().splitlines()))
            for phase in ("cold","warm"):
                for policy in ("serial","batched","prefix","chunked"):
                    label,credit,wrong,wait,finish,rss,wake=next(rows)
                    selected=[r for r in records if r.get("phase")==phase and r["policy"]==policy]
                    tasks=[t for item in selected for t in item["rows"]]
                    self.assertEqual(label,f"{index} · {phase} · {policy.title()}")
                    self.assertEqual(len(tasks),40)
                    self.assertEqual(sum(t["correct"] for t in tasks),int(credit))
                    self.assertEqual(sum(not t["correct"] for t in tasks),int(wrong))
                    for limit,field in ((wait,"queue_ms"),(finish,"latency_ms")):
                        ordered=sorted(t[field] for t in tasks)
                        self.assertAlmostEqual(float(limit),ordered[math.ceil(.95*40)-1]/1000,delta=.0051)
                    self.assertAlmostEqual(float(rss),max(r["summary"]["peak_worker_rss_bytes"] for r in selected)/2**20,delta=.0051)
                    self.assertAlmostEqual(float(wake),max(r["summary"]["host_wake_delay_ms"]["p99"] for r in selected),delta=.0051)

    def test_instruction_tables_recount_original_call_arguments(self):
        table=self.report.tables["Linux instruction comparison"]
        self.assertEqual(len(table),7)
        rows=iter(table[1:])
        for label in "ab":
            raw=(ROOT/f"serving/guidance-{label}.jsonl").read_bytes()
            observed=[item["offer"] for item in map(json.loads,raw.splitlines()) if "offer" in item]
            for arm,title in (("base","Original"),("repeat","Repeat"),("separate","Separate")):
                offers=[r for r in observed if r["variant"]==arm]
                self.assertEqual(len(offers),180)
                def ok(item):
                    calls=item["calls"]
                    return (not item["error"] and item["http_status"]==200 and item["elapsed_s"]<=60
                            and all(c["right_function"] for c in calls)
                            and [c["n"] for c in calls]==item["expected"]
                            and len(set(c["id_hash"] for c in calls))==len(calls))
                passed=[v for v in offers if ok(v)]
                counted=[sum(v["function"]==name and type(v["stage"]) is int and len(v["expected"])==2
                             for v in passed) for name in ("read_item","fetch_entry")]
                row=next(rows)
                self.assertEqual(row[0],f"{label.upper()} · {title}")
                self.assertEqual(list(map(int,row[1:-1])),[*counted,sum(v["stage"]=="extra" for v in passed),len(passed)])
                self.assertEqual(float(row[-1]),round(sorted(v["elapsed_s"] for v in offers)[170],2))
        data=(ROOT/"mac/native/pairs.jsonl").read_bytes()
        trials=list(map(json.loads,data.splitlines()))[2:-1]
        table=self.report.tables["First and repeated Apple tool requests"]
        self.assertEqual(len(table),5)
        for index,row in enumerate(table[1:]):
            arm=("default","plain")[index%2]
            subset=[t for t in trials if t["case"]["panel"]==index//2 and t["case"]["arm"]==arm]
            self.assertEqual(len(subset),18)
            totals=[sum(t["rows"][p]["arguments"]==t["case"]["expected"] and t["rows"][p]["elapsed_s"]<=90
                        for t in subset) for p in (0,1)]
            replies=[r for t in subset for r in t["rows"]]
            self.assertEqual(list(map(int,row[1:-1])),[*totals,sum(r["elapsed_s"]>90 for r in replies),
                                                       sum(len(r["arguments"])==1 for r in replies)])
            self.assertEqual(float(row[-1]),round(max(t["rows"][0]["elapsed_s"] for t in subset),2))
