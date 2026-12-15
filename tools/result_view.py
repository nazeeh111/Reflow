"""Render readable HTML with native controls, no scripts or remote resources."""
from __future__ import annotations

import argparse
from html import escape
import json
from pathlib import Path

from research.measure import file_hash
from research.simulation import require

ROOT = Path(__file__).resolve().parents[1]/"evidence"
CASES = {
    "reference": ("Reference", "Reference assumptions"),
    "tight": ("Tight memory", "A returned slab restores physical space"),
    "pinned": ("Pinned memory", "Releasing a slab restores no space"),
    "no_saving": ("No graph benefit", "Each replay costs as much as eager execution"),
    "slow_capture": ("Slow capture", "Capture exceeds the polling limit"),
    "reverse_ties": ("Reverse ties", "Reference settings with simultaneous arrivals reversed"),
}
POLICIES = {"serial":"Serial", "batch":"Batching", "chunk":"Small chunks", "prefix":"Prefix reuse",
            "graphs":"Fixed graphs", "fixed_joint":"Graphs + reuse", "adaptive":"Adaptive"}
PROBES = {"large_off":"1,024 · eager", "large_adaptive":"1,024 · adaptive",
          "small_off":"256 · eager", "small_adaptive":"256 · adaptive"}
MIB = 1 << 20


def fmt(n):
    return f"{n:,.2f}".rstrip("0").rstrip(".")


def signed(n):
    return ("+" if n>0 else "") + fmt(n)


def interval(pair):
    return "[" + ", ".join(map(signed,pair)) + "]"


def bar(s):
    on, other, rejected = s["credit"], s["completed"]-s["credit"], s["rejected"]
    require(min(on,other,rejected)>=0 and on+other+rejected==s["offered"], "lost arrival")
    label = f"{on} on time, {other} other completions, {rejected} rejected"
    parts = (f'<i class="{css}" style="flex:{int(n)} 0 0"></i>'
             for css,n in (("on",on),("other",other),("rejected",rejected)))
    return f'<div class="bar" role="img" aria-label="{label}">'+"".join(parts)+"</div>"


def table(title, columns, rows):
    out = [f'<table aria-label="{escape(title)}"><thead><tr>']
    out.extend(f'<th scope="col">{escape(col)}</th>' for col in columns)
    out.append('</tr></thead><tbody>')
    for row in rows:
        style = ' class="emphasize"' if row[0]=="Adaptive" else ""
        out.append(f'<tr{style}><th scope="row">{escape(row[0])}</th>')
        for label,value in zip(columns[1:],row[1:],strict=True):
            if label=="Outcomes":
                out.append(f'<td class="barcell">{bar(value)}</td>')
            else:
                out.append(f'<td data-label="{escape(label)}">{escape(str(value))}</td>')
        out.append('</tr>')
    out.append('</tbody></table>')
    return "\n".join(out)


def breakdown(key, phase, case):
    selected = case["phases"][phase]
    rows, settings = [], []
    for policy, name in POLICIES.items():
        s = selected[policy]
        rows.append([name,s,fmt(s["credit"]),fmt(s["rejected"]),fmt(s["p95_ms"])+" ms",
                     fmt(s["queue_p95_ms"])+" ms",fmt(s["peak_bytes"]/MIB)])
        sizes = [x[1:] for x in case["settings"][policy].split("-")[:3]]
        settings.append([name," / ".join(sizes),fmt(s["capture_us"]/1000)+" ms",fmt(s["replay"]),
                         fmt(s["poll_max_us"]/1000)+" ms",fmt(s["tokens_s"]),fmt(s["first_p95_ms"])+" ms"])
    label = f"{CASES[key][0]}, {phase}"
    t = table(f"Simulated task outcomes, {label}",
              ["Policy","Outcomes","On time","Rejected","p95 total","p95 queue","Peak MiB"], rows)
    config = table(f"Selected policies and operation costs, {label}",
                   ["Policy","Batch / chunk / pages","Capture time","Replays","Peak poll","Output tok/s","p95 first"],
                   settings)
    baseline = case["best_fixed"]
    diff = case["compared"][phase][baseline+"_to_adaptive"]
    panels = " and ".join(interval(p["paired_95"]) for p in diff["panels"])
    result = f"""<section class="phase {phase}" aria-label="{label}">
{t}
<div class="insight">
<div class="row"><h2>Adaptive compared with {POLICIES[baseline].lower()}</h2>
<span class="effect">{signed(diff['gained']-diff['lost'])} timely tasks</span></div>
<p>{diff['gained']} became timely · {diff['lost']} lost credit · {diff['lost_valid']} valid completions lost · {diff['changed_hits']} had different cache hits</p>
<p class="sub">Mean change per 31 offers {signed(diff['mean'])} · Paired 95% interval {interval(diff['paired_95'])} · Panels {panels}</p>
</div>
<details><summary>Configuration and timing</summary>
<p class="sub">Settings show the batch limit, prefill tokens and initial KV pages. Elapsed times include queueing and capture. Capture time and replay counts sum over 32 streams. Peak poll is the longest modeled gap between opportunities to process events.</p>
{config}
</details>"""
    if "large_adaptive" in selected:
        probes = []
        for policy, name in PROBES.items():
            s = selected[policy]
            probes.append([name,fmt(s["credit"]),fmt(s["rejected"]),fmt(s["release_us"]/1000)+" ms",
                           fmt(s["returned"]/MIB)])
        slabs = table(f"Memory return probes, {label}",
                      ["Control","On time","Rejected","Attempt time","Total MiB returned"], probes)
        result += f"""
<details><summary>What happens to the 336 MiB slab?</summary>
<p class="sub">All four controls use eight slots, prefix reuse and 448 initial pages. These probes are separate from tuning. The larger chunk allows a release attempt during warm preparation. A pinned allocation earns zero additional space. Times and returned bytes sum over all 32 streams.</p>
{slabs}
</details>"""
    return result+"\n</section>"


# Keep the release page tied to the independently checked study summaries.
MEASURED = {
    "serving/intermediate-a": "5bf4f457eed5b58162aba8eff492b200c6d6afc19c10e6db7796e93522a8b433",
    "serving/intermediate-b": "b2ab253b2edf5010b4bfd2d24a9dd4309c1c18b8f1c48c48e78a40073b5d1678",
    "serving/guidance-a": "e7f327cba0ba80eb9c83bb324839ce705d7c2cd6b44eeed2b55f76f9a5e198a9",
    "serving/guidance-b": "b90563f211ce57466a2548ca5375a826af6bf0bc8c1587b20eb9571a4e16b5aa",
    "serving/four": "6a42cc8d38e585f4217e5fac79590c3bbfc3717ff3644ff72be4672f88fe0415",
    "serving/primed": "9cc5c4d63023a599a516533259801cc8353a55fd35fa735fa98c08e13deefcab",
    "serving/prefill-a": "f5af19e6f7185cf2e2bb3b1b113c53f5ce01877a085581c903003e6d4c407b2a",
    "serving/prefill-b": "2d30b9044d4fecbd89facca80919efbab620e9703ef8f69a594f1c2ba2711f71",
    "serving/sampling-a": "6d7a4f568867b543d980187932deba79afca6fbfd01eaa90af0e0c4ba7c140c8",
    "serving/sampling-b": "4d2ed85cd9f310353585b5b80f9e02cbfba3e6d5f13cdceceb5609859a675dfe",
    "agent/codex-pairs": "1bcab040c96d547de12b740228bdb798a158f95ecfd91f5621744a50cb2cb137",
    "agent/planner-recheck": "7a8ec40f141434d79ea80640bcbaabfdff402b5adfefedf4bddce4127e18b9a8",
    "agent/codex-matched-a": "5707e82dedbc4910aa1442e2c3ae3084bd9249c2730164499d7a2aae75f4df16",
    "agent/codex-matched-b": "59834789c0dea6e6d5242ce30a0f100ffa43bc7ff96c8072989cd3565d6c58fc",
    "agent/codex-greedy-a": "7dc6c563ca7d23796e5a31ff4777be962e2979d4abfde5e3c2ddda4c206c060b",
    "agent/codex-greedy-b": "a15621a79993e03d1cbef0eb08b2e756bf4e55a0c851e2431794ee4ce47c4562",
    "agent/codex-steps-a": "175d94166b2c7466fcdd4bd44589acf557d4b1960e95ee6a1aff5c112b4d9b2f",
    "agent/codex-steps-b": "c19c767ec397f028adc26793891d005503726c8790dfa26b98ce0b6e07f3076f",
    "agent/codex-project": "0dec3b86454d11054f408660bc5725e36a1a821da5cc8b0e5dca230ed7966a5b",
}


def recorded(root,key):
    source=root/(key+".jsonl")
    summary=root/(key+"-summary.json")
    index=json.loads((root/"runs.json").read_bytes())
    require(file_hash(summary)==MEASURED[key] and file_hash(source)==index[key+".jsonl"]["sha256"],
            "changed measured inputs")
    return json.loads(summary.read_bytes())


def serving(root):
    totals,details=[],[]
    for code in ("a","b"):
        report=recorded(root,"serving/sampling-"+code)
        require(report["planned"]==576 and not report["passed"] and report["measured_vram"] is None,
                "different serving cohort")
        data=report["comparisons"]
        for mode,name in (("default","Default"),("unsampled","Sampling off"),("reflow","Reflow")):
            all_phases=[v["metrics"][mode] for v in data.values()]
            def count(field):
                return sum(row[field] for row in all_phases)
            require(count("arrivals")==192 and not count("incomplete"),"unexpected failures")
            totals.append([code.upper()+" · "+name,count("correct"),count("late"),count("rejected"),
                           str(count("credits"))+"/192",fmt(report["costs"][mode]["peak_rss"]["max"]/1e9)])
        for key in ("disabled-cold","disabled-warm","reuse-cold","reuse-warm"):
            reuse,phase=key.split("-")
            change=data[key]["changes"]["reflow-unsampled"]
            rows=data[key]["metrics"]
            first,second=rows["unsampled"],rows["reflow"]
            details.append([code.upper()+" · "+("On" if reuse=="reuse" else "Off")+" · "+phase,
                            first["credits"],second["credits"],interval(change["paired_95"]),
                            fmt(first["e2e_ms"]["p95"]/1000),fmt(second["e2e_ms"]["p95"]/1000)])
    return (table("CPU arrivals by worker",
                  ["Job · Worker","Correct","Late","Rejected","Credited","Tree GB"],totals),
            table("CPU matching and latency",
                  ["Job · Reuse · Phase","Stock¹","Reflow","95% per 8","Stock¹ p95 s","Reflow p95 s"],details))


def prefill(root, *, intermediate=False):
    rows=[]
    prefix="intermediate" if intermediate else "prefill"
    for code in ("a","b"):
        study=recorded(root,f"serving/{prefix}-{code}")
        require(study["planned"]==576 and study["vram"] is None and not study["serving_gain"]
                and study["hardware"]=="Intel(R) Xeon(R) 6975P-C","different prefill study")
        for mode,name in (("unsampled","Stock"),("reflow","Reflow")):
            for n in ((256,384,512) if intermediate else (128,256,512)):
                m=study["metrics"][f"{mode}-{n}-c1-tauto"]
                cold,warm=m["cold"],m["warm"]
                require(all(p["arrivals"]==48 and p["eligible"]==6 and p["incomplete"]==0
                            and p["rejected"]==0 for p in (cold,warm)),"unverified prefill group")
                rows.append([code.upper()+" · "+name,n,cold["correct"]+warm["correct"],
                             cold["credits"],warm["credits"],fmt(cold["e2e_ms"]["p95"]/1000),
                             fmt(warm["e2e_ms"]["p95"]/1000)])
    return table("Intermediate CPU prefill comparison" if intermediate else "Measured CPU prefill limits",
                 ["Job · Worker","Step","Correct / 96","Cold / 48","Warm / 48","Cold p95 s","Warm p95 s"],rows)


def guidance(root):
    rows=[]
    for code in "ab":
        study=recorded(root,"serving/guidance-"+code)
        require(study["passed"] and study["valid"] and study["offers"]==540
                and not study["gpu_measured"] and not study["serving_gain"], "different instruction evidence")
        for arm,title in [("base","Original"),("repeat","Repeat"),("separate","Separate")]:
            scores=study["scores"]
            total=scores["all"][arm]
            require(total["offers"]==180 and total["correct"]==total["credits"]
                    and not total["rejected"] and not total["late"] and not total["incomplete"],
                    "unconfirmed tool results")
            rows.append([f"{code.upper()} · {title}",scores["digit_pairs"][arm]["credits"],
                         scores["double"][arm]["credits"]-scores["digit_pairs"][arm]["credits"],
                         scores["extra"][arm]["credits"],total["credits"],fmt(total["time_s"]["p95"])])
    return table("Linux instruction comparison",["Job · Instruction","Digits / 36","Mixed / 36",
                 "Extra / 6","All / 180","End p95 s"],rows)


def native_calls(root):
    base=root/"mac/native"
    require(file_hash(base/"pairs.jsonl")=="1739f7ad57c59116a6f18f1c9c0e6a22761b86e1d06a9ea0de7579ec37c86ff6"
            and file_hash(base/"pairs-summary.json")=="4fc58bc4a1f3d1d3b1c704153e83194dc6fabb7106cd3d547316e0c379d06bd0",
            "changed Apple handler study")
    study=json.loads((base/"pairs-summary.json").read_bytes())
    require(not study["eligible_for_opt_in_review"] and not study["default_change"]
            and len(study["panels"])==2, "different Apple controls")
    rows=[]
    for code,panel in zip("AB",study["panels"],strict=True):
        for key,name in (("default","Default"),("plain","No repack")):
            data=panel["scores"][key]
            rows.append([f"{code} · {name}",data["first"]["credited"],data["repeat"]["credited"],
                         data["all"]["late"],data["all"]["first_only"],fmt(data["first"]["latency_s"]["p95"])])
    return table("First and repeated Apple tool requests",["Panel · CPU","First / 18","Repeat / 18",
                 "Late","Missed calls","First p95 s"],rows)


HANDLER_FILES = {
    "slot-math.jsonl": "7b379a20984d3886ec345e690ec198ab97191bcecb29161ec0306437292c19d9",
    "slot-math-summary.json": "2a58bef64bb63447a9d7d4c9c5bcfb348a234d15935bd49bdc0de41bb67424a2",
    "live-slots.jsonl": "2107c9026048909c4f8e2d25d575e8443c1ed7fe7e2eace731b5f72f3e0be4e1",
    "live-slots-summary.json": "f617e4e979e694b7209cfece8a84b22faca32d2af4c07ce7ead5b04760f2265c",
    "live-slots-link.json": "335644f60be9cd67e4a47239fad826fa32629148c50ce9d8b1d93e715be91c5f",
    "route-cache.jsonl": "022578d774d69d4790548ec9098239efe5af356bada4f37755f6fdbce78c7494",
    "route-cache-summary.json": "d76e84a115e749153b729c45e83c5b8ecbec11da62c29f0bd2485df0c69cf865",
}


def planner(root):
    rows=[]
    for key,label in (("codex-project","First run"), ("planner-recheck","New machine")):
        report=recorded(root,"agent/"+key)
        raw=list(map(json.loads,(root/"agent"/(key+".jsonl")).read_bytes().splitlines()))
        seconds=[fmt(r["elapsed_s"]) for r in report["rows"]]
        require(report["correct"]==len(seconds)==3 and not report["serving_gain"]
                and not report["gpu_measured"] and not any(r["rejected"] for r in report["rows"]),
                "changed planner controls")
        rows.append([label,fmt(raw[1]["ready_s"]),*seconds,report["correct"],report["credits"]])
    return table("Disconnected planner runs",["CPU check","Startup s","1 slot s","2 slots s","4 slots s",
                 "Correct / 3","Timely / 3"],rows)


def planner_steps(root):
    rows=[]
    for panel in "ab":
        report=recorded(root,"agent/codex-steps-"+panel)
        require(not report["serving_gain"] and not report["gpu_measured"] and report["offers"]==36,
                "unexpected planner sample")
        if "stopped" in report:
            rows.append([panel.upper()+" · stopped","–","–","–","–","–","–","–"])
            continue
        for step in ("256","512"):
            r=report["metrics"][step]
            require(r["credit"]==r["warm"]+r["first"]<=r["correct"]<=18,
                    "planner cohort changed")
            rows.append([panel.upper()+" · "+step,r["correct"],r["eligible"],r["first"],r["warm"],
                         r["with_launch"],fmt(r["task_s"]["p95"]),fmt(r["peak_rss"]/(1<<30))])
    return table("Planner tasks by prefill limit",["Job · Step","Correct / 18","Eligible / 18",
                 "First / 6","Warm / 12","With launch / 18","Task p95 s","RSS GiB"],rows)


def planner_greedy(root, *, paired=False):
    prefix="codex-matched" if paired else "codex-greedy"
    first="Planner tasks after tool formatting" if paired else "Planner tasks with explicit sampling"
    second="Two-turn input and usage checks" if paired else "Paired planner inputs and worker usage"
    outcomes=[]
    matches=[]
    for panel in "ab":
        report=recorded(root,"agent/"+prefix+"-"+panel)
        require(not report["serving_gain"] and not report["gpu_measured"] and report["offers"]==36,
                "unexpected controlled planner sample")
        if "stopped" in report:
            outcomes.append([panel.upper()+" · stopped",*["–"]*7])
            matches.append([panel.upper()+" · stopped",*["–"]*6])
            continue
        for step in ("256","512"):
            metrics=report["metrics"][step]
            calls=report["stream"]["settings"][step]
            require(metrics["credit"]==metrics["first"]+metrics["warm"]<=metrics["correct"]<=18
                    and metrics["eligible"]<=calls["verified_tasks"]<=18
                    and calls["verified_calls"]<=calls["calls"],"changed sampling evidence")
            outcomes.append([panel.upper()+" · "+step,metrics["correct"],metrics["eligible"],
                             metrics["first"],metrics["warm"],metrics["credit"],metrics["late"],
                             str(calls["verified_calls"])+" / "+str(calls["calls"])])
        counts=report["stream"]["matched_tasks"]
        matches.append([panel.upper(),*[counts[k] for k in ("first_client_inputs","first_inputs","first_wires",
                        "first_usage","all_wires","all_usage")]])
    return (table(first,["Job · Step","Correct / 18","Eligible / 18",
                  "First / 6","Warm / 12","Timely / 18","Late","Valid calls / seen"],outcomes),
            table(second,["Job","Original input","Paired input + tools",
                  "First body","First usage","All bodies","All usage"],matches))


def handler_cache(root):
    base=root/"mac/native"
    for name,digest in HANDLER_FILES.items():
        require(file_hash(base/name)==digest,"unexpected handler measurement")
    report=json.loads((base/"route-cache-summary.json").read_bytes())
    require(report["offers"]==72 and report["distinct_questions"]==1
            and not any(report[k] for k in ("change_default","serving_gain","measured_gpu")),
            "unexpected reuse study")
    rows=[]
    for setting,name in (("default","Default"),("plain","No repack")):
        for key,flag in (("fresh","Off"),("reuse","On")):
            a,b=[report["scores"][setting+"/"+key+"/"+n] for n in ("first","repeat")]
            require(a["offers"]==b["offers"]==9,"incomplete handler study")
            rows.append([name+" · "+flag,a["correct"],b["correct"],a["credit"]+b["credit"],
                         a["late"]+b["late"],b["tokens"]["p50"],fmt(b["elapsed_s"]["p95"])])
    return table("Repeated handler calls with and without reuse",["CPU · Reuse","First / 9",
                 "Repeat / 9","Timely / 18","Late / 18","Prompt p50","Repeat p95 s"],rows)


def agents(root):
    pairs=recorded(root,"agent/codex-pairs")
    project=recorded(root,"agent/codex-project")
    require(not pairs["gain_claim"] and not project["serving_gain"] and not project["gpu_measured"]
            and project["credits"]==project["correct"]==len(project["rows"])==3,
            "different Codex study")
    rows=[]
    for phase in ("cold","warm"):
        for mode,name in (("stock","Magnitude"),("reflow","Reflow")):
            r=pairs["results"][mode][phase]
            require(r["scheduled"]==8 and r["late"]==r["rejected_calls"]==0,"different agent cohort")
            rows.append([name+" · "+phase,f'{r["credits"]}/8',r["scheduled"]-r["correct"],
                         fmt(r["total_s"]["p95"]),fmt(r["queue_ms"]["p95"]),
                         fmt(r["rss_bytes"]["max"]/1e9),fmt(r["wake_p99_ms"]["max"])])
    return table("Disconnected agent tasks",
                 ["Worker · Phase","Credited","Wrong","p95 s","Queue ms","RSS GB","Wake ms"],rows)




def measured(root):
    rows = []
    for key,name in (("four","Prior burst"),("primed","Serial priming")):
        data = recorded(root,"serving/"+key)
        row = [name]
        timings = []
        for n in (2,4):
            metric = data["metrics"][f"reuse-{n}-warm"]
            require(metric["arrivals"]==metric["correct"]==48, "changed measured cohort")
            row.append(f"{metric['credited']}/48")
            timings.append(fmt(metric["queue_ms"]["p95"]/1000)+" s")
        change = [-v for v in reversed(data["two_minus_four"]["reuse-warm"]["paired_95"])]
        rows.append([*row,*timings,interval(change)])
    return table("Recorded CPU warm bursts",
                 ["History","Two active","Four active","p95 queue, two","p95 queue, four","95% change per 8"], rows)


def memory_check(root):
    folder=root/"simulation"
    occupancy=folder/"occupancy.json"
    pools=folder/"allocator-check.json"
    require(file_hash(occupancy)=="582a3aacf0f65e61264ddd47df354b47a4ad586050028fb345d9fe2918da1e1d"
            and file_hash(pools)=="92f60fba0e744d88f5bc0934fa25e992bafa775a886f7a2fcf9c86fef32d63ac",
            "changed allocation audit")
    fix=json.loads(occupancy.read_bytes())
    audit=json.loads(pools.read_bytes())["replay"]
    require(fix["source"]==audit["source"]==file_hash(folder/"replays.jsonl")
            and not audit["gpu_measured"] and audit["physical_bytes_reclaimed"] is None
            and all(m["peak"]==m["recorded"] for m in fix["groups"].values()),"different audit scope")
    count=sum(m["phases"] for m in fix["groups"].values())
    high=max(c["peak"]-c["recorded"] for c in fix["changes"])
    blocks=sum(x["phases"] for x in audit["groups"].values())
    graphs=audit["graph_histories"]+audit["boundary_probes"]
    return (f'<p class="sub">Checking every grant found {len(fix["changes"])} of {count:,} phases '
            f'briefly held up to {high} more KV pages than the end-of-batch reading. '
            'The reserved pool size, group maxima and deadline counts stayed the same.</p>'
            f'<p class="sub">On CPU, the vLLM block pool checked {blocks} simulated histories with '
            f'externally chosen reservations. Magnitude’s graph accounting checked {graphs} histories '
            'with synthetic launch counts. Neither test measured free VRAM or ran GPU kernels.</p>')


def native(root):
    folder=root/"mac/native/replication"
    path=folder/"report.json"
    require(file_hash(path)=="4a8c9ef706629deb6f2ae52a2c2a2df5aae5105abd21b03f2be7c525db8aa5f3",
            "changed Apple CPU report")
    summary=json.loads(path.read_bytes())
    require(summary["draw"]==file_hash(folder/"draw.jsonl") and not summary["runtime_gain"],
            "changed Apple CPU inputs")
    rows=[]
    for index,panel in enumerate(summary["panels"],1):
        require(panel["sha256"]==file_hash(folder/f"panel-{index}.jsonl") and panel["compared"]==480
                and panel["differences"]==0,"changed native panel")
        for phase in ("cold","warm"):
            for key in ("serial","batched","prefix","chunked"):
                m=panel["results"]["phases"][phase]["split/"+key]
                require(m["tasks"]==40 and m["valid_runs"]==8 and m["correct"]==m["credited"]
                        and not m["late"] and not m["rejected"],"unverified native outcomes")
                rows.append([f"{index} · {phase} · {key.title()}",m["credited"],m["failed"],
                             fmt(m["queue_ms"]["p95"]/1000),fmt(m["latency_ms"]["p95"]/1000),
                             fmt(m["peak_worker_rss_bytes"]["max"]/MIB),fmt(m["host_p99_ms"]["max"])])
    return table("Native Apple CPU replay",
                 ["Panel · Phase · Policy","Credited / 40","Wrong","Wait p95 s","Finish p95 s","RSS MiB","Wake ms"],rows)


def render(root=ROOT):
    location = root/"simulation"
    receipt = json.loads((location/"receipt.json").read_bytes())
    ledger = location/"replays.jsonl"
    report = location/"summary.json"
    require(receipt["hardware"] is False and receipt["summary"]==file_hash(report)
            and receipt["sha256"]==file_hash(ledger),"unverified simulation data")
    summary = json.loads(report.read_bytes())
    require(summary["simulated"] and not summary["hardware_measurement"] and not summary["promotion"]
            and summary["ledger"]==receipt["sha256"] and set(summary["cases"])==set(CASES),
            "incorrect source type or scenario set")
    with ledger.open("rb") as f:
        cfg = json.loads(f.readline())["frozen"]
    profiles = {v["name"]:v for v in cfg["scenarios"]}
    controls, selectors, panels = [], [], []

    def choice(group, code, label, active):
        checked = " checked" if active else ""
        controls.append(f'<input type="radio" id="pick-{code}" name="{group}"{checked}>'
                        f'<label for="pick-{code}">{label}</label>')
        selectors.append(f'#pick-{code}:checked ~ .panels .{code}{{display:block}}')

    for key,(name,note) in CASES.items():
        choice("scenario", key, name, key=="reference")
        cost, case = profiles[key], summary["cases"][key]
        offers = case["phases"]["warm"]["serial"]["offered"]
        panels.append(f'<div class="condition {key}">')
        panels.append(f'<p class="sub">{note} · {fmt(cost["room"]/MIB)} MiB headroom · '
                      f'{fmt(cost["capture"]/1000)} ms per capture · {fmt(offers)} scored offers per row</p>')
        panels.append('<div class="legend"><span><i></i>Assumed valid and on time</span>'
                      '<span><i class="other"></i>Other completions</span>'
                      '<span><i class="rejected"></i>Rejected</span></div>')
        panels.extend(breakdown(key,phase,case) for phase in ("cold","warm"))
        panels.append('</div>')
    controls.append('<span class="break"></span>')
    for phase in ("cold","warm"):
        choice("phase", phase, phase.capitalize(), phase=="warm")
    page = Path(__file__).with_name("results.template.html").read_text(encoding="utf-8")
    totals, comparisons = serving(root)
    controlled, matches = planner_greedy(root)
    turns, usage = planner_greedy(root,paired=True)
    values = dict(GREEDY=controlled, MATCHED=matches, TURNS=turns, USAGE=usage, PLANNER=planner(root), PLANNER_STEPS=planner_steps(root), HANDLER_CACHE=handler_cache(root),
                  ALLOCATOR=memory_check(root), NATIVE=native(root), NATIVE_CALLS=native_calls(root),
                  LINUX_GUIDANCE=guidance(root), INTERMEDIATE=prefill(root,intermediate=True),
                  SERVING=totals, PAIRS=comparisons, PREFILL=prefill(root), AGENT=agents(root), SELECTORS="\n".join(selectors), CONTROLS="\n".join(controls),
                  PANELS="\n".join(panels), CPU=measured(root), HASH=summary["ledger"])
    for name,value in values.items():
        marker = f"@@{name}@@"
        require(page.count(marker)==1, "invalid report template")
        page = page.replace(marker,value)
    return page


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true",help="compare with the distributed page")
    opts = parser.parse_args()
    output = ROOT/"simulation/results.html"
    body = render().encode()
    if opts.check:
        require(output.read_bytes()==body,"offline view differs from the verified results")
    else:
        output.write_bytes(body)
    print(file_hash(output),output.name)
