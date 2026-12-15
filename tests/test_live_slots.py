"""Refuse apparent cancellation passes without an observed, matching live slot."""
import copy
import unittest

from research import live_slots as live


EVENTS = [["launch", 0, 0], ["launch", 1, 11], ["cancel", None, 0], ["release", 0, 0],
          ["launch", 0, 14], ["release", 0, 14], ["release", 1, 11]]


def answer(case, role, text):
    row = dict(role=role, api=case[role], request=live.identity(live.body(case, role)),
               channel=int(case["kind"]=="live" and role=="keep"), chunks=4, events=4,
               visible=0, closed=role=="stop", arrival_s=1.2, end_s=4.6)
    if role!="stop":
        row.update(answer=live.identity(dict(text=text, calls=[])), numeric=text,
                   tool_count=0, correct=live.correct(text, role))
    if case["kind"]=="live":
        if role=="stop":
            row.update(boundary_s=1.6, visible=2, end_s=2.4)
        elif role=="keep":
            row.update(boundary_s=2., visible=1, arrival_s=1.7)
        else:
            row.update(arrival_s=2.5, end_s=3.5)
    return row


def example():
    rows = [dict(configuration=live.SPEC, plan=live.identity(list(live.plan())),
                 inputs=dict(weights=live.SPEC["weights"],probe="1"*64,driver="2"*64,cpp="3"*64,support="4"*64),
                 forecast=dict(workload=vars(live.WORK), fit="likely", ram_available=8<<30, ram_needed=2<<30))]
    for case in live.plan():
        mixed = case["kind"]=="live"
        events = copy.deepcopy(EVENTS) if mixed else [["launch", 0, 0], ["release", 0, 0]]
        texts = dict(stop="", keep="1,2,3,4,5,6,7,8", after="6")
        roles = list(texts) if mixed else [case["kind"]]
        rows.append(dict(case=case, events=events, ready_s=1., wall_s=5., peak_child=1<<30,
                         answers=[answer(case, role, texts[role]) for role in roles],
                         wake_ms=dict(n=100, min=0, max=0, p50=0, p95=0, p99=0), wake_sum_ms=0))
    return rows + [dict(stable=True)]


class LiveSlots(unittest.TestCase):
    def test_allow_observation_after_deadline_without_changing_credit(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from pathlib import Path
        ledger=Path(__file__).resolve().parents[1]/"evidence/mac/native/live-slots-startup.jsonl"
        self.assertEqual(live.file_hash(ledger),"50b3e075f4d658e80e21da1a3c1650857757d2ea019626f35bd69289f5d71cb3")
        header,stop=map(live.strict_json,ledger.read_bytes().splitlines())
        self.assertEqual(stop,dict(exception="TimeoutError",stopped=0,unscored=45))
        frames=ledger.with_name("live-slots-startup-frames.json")
        self.assertEqual(live.file_hash(frames),"ed24aed1d12dc3d672faff979a9b6080cfc2b41fe8e483d50fc86ea58b45d123")
        trace=live.strict_json(frames.read_bytes())
        self.assertEqual(trace["record_sha256"],live.file_hash(ledger))
        self.assertEqual(trace["selected_source_frames"][-2:],
                         [["live_slots.py",187,"exercise"],["portable_routes.py",39,"read"]])
        self.assertIsNone(trace["measured_wait_s"])
        self.assertEqual(header["configuration"]["seconds"],live.SPEC["seconds"])
        self.assertEqual(live.SPEC["seconds"],90)
        pipe=live.SlotStream(SimpleNamespace(stdout=1))
        with patch.object(live.select,"select",return_value=([],[],[])) as wait:
            with self.assertRaises(TimeoutError):
                pipe.read()
            wait.assert_called_once_with([1],[],[],900)
            pipe.pending.extend(b"READY\nXYZ")
            self.assertEqual(pipe.read(),b"READY\n")
            self.assertEqual(pipe.read(3),b"XYZ")
            self.assertEqual(wait.call_count,1)

    def test_partial_mac_run_keeps_observations_without_granting_a_pass(self):
        from pathlib import Path
        from tools.report import SENSITIVE
        file=Path(__file__).resolve().parents[1]/"evidence/mac/native/live-slots-interrupted.jsonl"
        self.assertEqual(live.file_hash(file),"feceab5448567f6b0980f25d14d858d4ae4b11cd1e8cacada93393fc767ae330")
        self.assertIsNone(SENSITIVE.search(file.read_text(encoding="ascii")))
        rows=list(map(live.strict_json,file.read_bytes().splitlines()))
        self.assertEqual(len(rows),16)
        self.assertEqual(sum(r["ready_s"]>180 for r in rows[1:]),6)
        self.assertEqual(rows[0]["configuration"],live.SPEC)
        self.assertEqual(rows[0]["plan"],live.identity(list(live.plan())))
        self.assertEqual(rows[0]["inputs"]["probe"],"7ff8ed5e0de34bceec4a1bf8d338b6ca47669f327e11655b82b224702ea230cc")
        self.assertEqual([r["case"] for r in rows[1:]],list(live.plan())[:15])
        self.assertNotIn("stable",rows[-1])
        with self.assertRaises(ValueError):
            live.grade(rows)
        for i in range(1,len(rows),3):
            group={r["case"]["kind"]:r for r in rows[i:i+3]}
            mixed=group["live"]
            self.assertEqual(live.observe(mixed["events"],True),
                             dict(complete=True,overlap=True,reused=True))
            for role,item in zip(("stop","keep","after"),mixed["answers"],strict=True):
                correct=live.score(item,mixed["case"],role,int(role=="keep"),mixed["ready_s"],mixed["wall_s"])
                if role=="stop":
                    self.assertFalse(correct)
                    continue
                self.assertTrue(correct)
                ref=group[role]
                self.assertTrue(live.observe(ref["events"],False)["complete"])
                [reference]=ref["answers"]
                self.assertTrue(live.score(reference,ref["case"],role,0,ref["ready_s"],ref["wall_s"]))
                self.assertEqual(item["answer"],reference["answer"])
                self.assertGreater(item["end_s"]-item["arrival_s"],live.SPEC["seconds"])
                self.assertGreater(reference["end_s"],live.SPEC["seconds"])


    def test_log_requires_both_active_slots_and_cancelled_slot_reused(self):
        log = [b"1.02 I slot launch_slot_: id  0 | task 0 | processing task, is_child = 0",
               b"1.12 I slot launch_slot_: id  1 | task 11 | processing task, is_child = 0",
               b"1.18 W srv          stop: cancel task, id_task = 0",
               b"1.23 I slot      release: id  0 | task 0 | stop processing: n_tokens = 48, truncated = 0"]
        self.assertEqual(live.lifecycle(log), EVENTS[:4])
        self.assertEqual(live.observe(EVENTS, True), dict(complete=True, overlap=True, reused=True))
        late = [EVENTS[i] for i in (0, 1, 6, 2, 3, 4, 5)]
        self.assertFalse(live.observe(late, True)["overlap"])
        separated = [EVENTS[i] for i in (0, 1, 2, 3, 6, 4, 5)]
        self.assertFalse(live.observe(separated, True)["reused"])
        self.assertFalse(live.observe(EVENTS[:-1], True)["complete"])
        for altered in (EVENTS[:1]+EVENTS, EVENTS[:3]+EVENTS[4:], EVENTS[:2]+EVENTS[3:4]*2):
            with self.assertRaises(ValueError):
                live.observe(altered, True)

    def test_credit_is_separate_from_byte_identity_and_overlap(self):
        data = example()
        result = live.grade(data)
        self.assertTrue(result["all_pass"])
        self.assertEqual((result["verified"],result["counts"]["timely"]),(9,36))
        self.assertFalse(result["measured_gpu"] or result["speedup"])
        data[3]["answers"][1] = answer(data[3]["case"], "keep", "1, 2,3,4,5,6,7,8")
        report = live.grade(data)
        self.assertFalse(report["all_pass"])
        self.assertEqual((report["verified"],report["counts"]["correct"]),(8,36))
        data[3]["answers"][1] = answer(data[3]["case"], "keep", "1,2,3,4,5,6,7,8")
        data[-2]["peak_child"] = 3<<30
        report = live.grade(data)
        self.assertEqual(report["verified"],9)
        self.assertFalse(report["all_pass"])
        self.assertTrue(all(r["keep"] and r["after"] for r in report["groups"]))

    def test_missing_or_late_work_cannot_pass(self):
        sample=example()
        for issue in ("shift", "stale", "changed", "omitted", "bool", "broken", "uncharged", "partial", "clock"):
            data=copy.deepcopy(sample)
            a,b,c=data[3]["answers"]
            if issue=="shift":
                c["channel"]=1
            elif issue=="stale":
                b["answer"]=c["answer"]
            elif issue=="changed":
                b["request"]=c["request"]
            elif issue=="omitted":
                data.pop(9)
            elif issue=="bool":
                b["visible"]=True
            elif issue=="broken":
                data[3]["events"][3][2]=11
            elif issue=="uncharged":
                c["correct"]=False
            elif issue=="partial":
                c["closed"]=True
            elif issue=="clock":
                a["end_s"]=c["end_s"]
            with self.assertRaises(ValueError, msg=issue):
                live.grade(data)
        data=example()
        data[1].update(ready_s=90., wall_s=94.)
        data[1]["wake_ms"]["n"]=1880
        data[1]["answers"][0].update(arrival_s=90.1, end_s=92.)
        report=live.grade(data)
        self.assertEqual((report["counts"]["late"],report["counts"]["timely"]),(1,35))
        self.assertFalse(report["all_pass"])

    def test_only_visible_nonterminal_tokens_allow_interruption(self):
        self.assertTrue(live.partial(dict(type="response.output_text.delta",delta="A")))
        self.assertTrue(live.partial(dict(type="content_block_delta",delta=dict(type="text_delta",text="A"))))
        self.assertTrue(live.partial(dict(choices=[dict(delta=dict(content="A"))])))
        self.assertFalse(live.partial(dict(type="response.created")))
        for stop in ("[DONE]", dict(type="response.completed"), dict(type="message_stop"),
                     dict(choices=[dict(finish_reason="stop")])):
            with self.assertRaises(ValueError):
                live.partial(stop)

    def test_replay_all_measured_apple_slots_separately(self):
        from collections import Counter
        from pathlib import Path
        from tools.report import SENSITIVE
        root=Path(__file__).resolve().parents[1]/"evidence/mac/native"
        digests={
            "live-slots.jsonl":"2107c9026048909c4f8e2d25d575e8443c1ed7fe7e2eace731b5f72f3e0be4e1",
            "live-slots-summary.json":"f617e4e979e694b7209cfece8a84b22faca32d2af4c07ce7ead5b04760f2265c",
            "live-slots-link.json":"335644f60be9cd67e4a47239fad826fa32629148c50ce9d8b1d93e715be91c5f",
        }
        for name,wanted in digests.items():
            self.assertEqual(live.file_hash(root/name),wanted)
            self.assertIsNone(SENSITIVE.search((root/name).read_text(encoding="ascii")))
        rows=list(map(live.strict_json,(root/"live-slots.jsonl").read_bytes().splitlines()))
        report=live.grade(rows)
        self.assertEqual(report,live.strict_json((root/"live-slots-summary.json").read_bytes()))
        self.assertFalse(report["speedup"] or report["measured_gpu"])
        link=live.strict_json((root/"live-slots-link.json").read_bytes())
        prior=live.strict_json((root/"route-link.json").read_bytes())
        self.assertEqual((link["archives"],link["inputs"]),(prior["archives"],prior["inputs"]))
        self.assertEqual(link["binary"],rows[0]["inputs"]["probe"])
        self.assertEqual(link["cpp"],rows[0]["inputs"]["cpp"])
        self.assertEqual(len(link["archives"]),14)
        self.assertEqual(len(rows),29)
        cases=Counter()
        matches=late=correct=0
        on_time=Counter()
        for name in ("routes","suite-default","suite-plain"):
            plan=live.strict_json((root/(name+".jsonl")).read_bytes().splitlines()[0])["plan"]
            self.assertEqual(plan["ram_needed"],2166807264)
            self.assertEqual(plan["ram_needed"]+plan["workload"]["reserve"],3240549088)
        for start in range(1,28,3):
            group={r["case"]["kind"]:r for r in rows[start:start+3]}
            active=group["live"]
            cases[active["case"]["stop"]]+=1
            first,second,cancel,release,resume,*finish=active["events"]
            _,keep,after=active["answers"]
            self.assertGreaterEqual(after["end_s"]-keep["arrival_s"],128.60)
            self.assertEqual([first[0],second[0]],["launch","launch"])
            self.assertNotEqual(first[1],second[1])
            self.assertEqual(cancel,["cancel",None,first[2]])
            self.assertEqual(release,["release",first[1],first[2]])
            self.assertEqual(resume[:2],["launch",first[1]])
            self.assertNotIn(resume[2],(first[2],second[2]))
            self.assertCountEqual(finish,[["release",*resume[1:]],["release",*second[1:]]])
            both=True
            for answer in active["answers"][1:]:
                [reference]=group[answer["role"]]["answers"]
                self.assertEqual(reference["request"],answer["request"])
                both &= bool(reference.get("answer") and reference.get("answer")==answer.get("answer"))
                late += answer["end_s"]-answer["arrival_s"]>90
                late += reference["end_s"]>90
                if answer["end_s"]-answer["arrival_s"]<=90:
                    on_time[answer["role"]]+=1
                if reference["end_s"]<=90:
                    on_time["reference"]+=1
                correct += answer["correct"]+reference["correct"]
            matches+=both
        self.assertEqual(cases,{"chat":3,"messages":3,"responses":3})
        self.assertEqual(on_time,{"after":2,"reference":1})
        self.assertEqual(matches,report["verified"])
        self.assertEqual(report["counts"]["timely"],sum(on_time.values()))
        self.assertEqual(late,report["counts"]["late"])
        self.assertEqual(correct,report["counts"]["correct"])
        self.assertEqual(report["responses"],36)
        self.assertEqual(report["interruptions"],9)
