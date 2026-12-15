"""Protection against mistaking two different planner results for matched input."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from research import agent_steps as steps, greedy, greedy_gateway as gateway, matched_turn
from research import project_check as project
from tests.test_agent_steps import rows
from tests.test_greedy import controlled, REG, SHA, IDS


def history(command,plan,trial):
    text=(f"Chunk ID: x{trial}\nWall time: 0.{trial}447 seconds\nProcess exited with code 0\n"
          "Original token count: 100\nOutput:\n"+json.dumps(plan,indent=2)+"\n")
    return [dict(type="function_call",name="exec_command",arguments=json.dumps(dict(cmd=command)),
                 id="fc_"+str(trial),call_id=f"call_{trial}"),
            dict(type="function_call_output",id="fco_"+str(trial),call_id=f"call_{trial}",
                 output=[dict(type="input_text",text=text)])]


def matching_study(panel):
    seed=greedy.check_registration(REG,SHA,panel,IDS[panel],14,matched_turn.STUDY)
    draw=greedy.draw(seed,panel,matched_turn.STUDY)
    with patch.object(steps,"draw",return_value=draw):
        data=rows(panel)
    cfg=data[0]["configuration"]
    cfg.update(study=matched_turn.STUDY,controls=greedy.CONTROLS,registration=REG,capture_ms=14)
    data[0]["id"]=steps.identity(cfg)
    data[3]["seed"]=seed
    base=controlled(panel)
    for r,template in zip(data,base,strict=True):
        if "task" in r:
            r["calls"]=template["calls"]
            task=r["request"]
            args=task["context"],task["slots"]
            for call in r["calls"]:
                call.update(argument_events=2 if call["first"] else 0,text_events=0 if call["first"] else 2,
                            first_kind="argument" if call["first"] else "text",issue=0)
                call["command"]=steps.identity(" ".join(project.command(*args)))
            r["calls"][1]["projection"]=dict(
                raw_result=steps.identity([task,r["task"][1]]),result=steps.identity(task),
                arguments=steps.identity(args),observed_kv=project.expected(*args))
    return data


class MatchedTurns(unittest.TestCase):
    def test_two_request_digests_from_real_cli_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            group=matched_turn.draw(234,"a")[0]
            task=group["tasks"][2]
            c,n=task["context"],task["slots"]
            cmd=project.command(c,n)
            plan=json.loads(self.local_plan(root,c,n))
            self.assertTrue(project.matches_plan(plan,c,n))
            def pair(trial,step):
                first=dict(input=[dict(role="developer",content=str(trial)),
                                  dict(role="user",content=project.question(c,n))],
                           model=project.MODEL,stream=True,tools=[])
                conversation=gateway.PairedPrompts(greedy.configure(root,group,step,paired=True))
                a,x=gateway.samples(json.dumps(first),conversation)
                first["input"].extend(history(" ".join(cmd),dict(plan,disk_available=trial,disk_margin=trial),trial))
                b,y=gateway.samples(json.dumps(first),conversation)
                self.assertEqual(y["projection"]["observed_kv"],plan["kv"])
                received=json.loads(b)["input"][-1]["output"][0]["text"]
                self.assertEqual(json.loads(received.split("\nOutput:\n")[1]),
                                 {k:v for k,v in plan.items() if k not in ("disk_margin","disk_available")})
                return a,b,x,y
            a,b,x,y=pair(1,256)
            other,tail,u,v=pair(2,512)
            self.assertNotEqual(x["client_hash"],u["client_hash"])
            self.assertNotEqual(y["client_hash"],v["client_hash"])
            self.assertNotEqual(y["projection"]["raw_result"],v["projection"]["raw_result"])
            self.assertEqual((a,b),(other,tail))
            self.assertNotIn("Chunk ID",json.dumps([x,y,u,v]))
            self.assertNotIn("Wall time",json.dumps([x,y,u,v]))

    @staticmethod
    def local_plan(root,context,slots):
        project.prepare(root)
        return subprocess.check_output([sys.executable,*project.command(context,slots)[1:]],cwd=root)

    def test_preserve_value_and_other_arguments_never_insert_expected_answer(self):
        c,n=20245,1
        cmd=" ".join(project.command(c,n))
        plan=dict(name=project.TEST_MODEL,sha256=project.CATALOG[project.TEST_MODEL]["sha256"],
                  kind="estimate",device="cpu",engine="magnitude",kv=17,
                  workload=dict(context=c,concurrency=n),disk_available=1,disk_margin=0)
        def request():
            return dict(input=history(cmd,plan,2))
        message=request()
        message["input"][0]["arguments"]=json.dumps(dict(cmd=cmd,yield_time_ms=14))
        new,obs=matched_turn.render(message,0,cmd)
        self.assertEqual(obs["observed_kv"],17)
        self.assertNotEqual(17,project.expected(c,n))
        self.assertEqual(message["input"][0]["arguments"],new["input"][0]["arguments"])
        self.assertEqual(new["input"][0]["call_id"],new["input"][1]["call_id"])
        for mutate in (lambda s:s.reverse(),lambda s:s[0].update(call_id="other"),
                       lambda s:s[1].update(output="Process exited with code 1\nOutput:\n{}"),
                       lambda s:s[0].update(arguments=json.dumps(dict(cmd=cmd+" --bad"))),
                       lambda s:s[1]["output"].append(dict(type="input_text",text="extra")),
                       lambda s:s.append(s[1])):
            different=request()
            mutate(different["input"])
            with self.assertRaises(ValueError):
                matched_turn.render(different,0,cmd)

    def test_gate_does_not_credit_unmatched_history(self):
        data=matching_study("a")
        # The 89 s fixtures at 512 also have a 2 s gap. The registered
        # score improves while the stricter inter-submission check vetoes it.
        result=steps.score(data)
        self.assertEqual(result["metrics"]["512"]["credit"],18)
        self.assertEqual(result["gap_sensitivity"]["credits"],{"256":12,"512":12})
        self.assertFalse(result["qualified"])
        for row in data:
            if "task" in row and row["task"][1]==512 and row["task"][2]>0:
                r=row["reading"]
                for k in ("submitted_s","finished_s","profile_s"):
                    r[k]-=2
        report=steps.score(data)
        self.assertTrue(report["qualified"])
        self.assertEqual(report["turns"]["matched_pairs"],18)
        self.assertEqual(report["turns"]["distinct"],{"arguments":18,"result":18})
        self.assertEqual(report["turns"]["onset"]["1"]["argument_first"],36)
        task=data[10]
        self.assertTrue(greedy.confirmed(task))
        with patch.dict(task["calls"][0],text_events=2,argument_events=0):
            self.assertFalse(greedy.confirmed(task))
        for value in (None,{},dict(task["calls"][1]["projection"],observed_kv=4)):
            with patch.dict(task["calls"][1],projection=value):
                self.assertFalse(greedy.confirmed(task))
        task["calls"][1]["wire"]="a"*64
        self.assertFalse(steps.score(data)["qualified"])
        data[0]["configuration"]["study"]="codex-greedy"
        data[0]["id"]=steps.identity(data[0]["configuration"])
        with self.assertRaises(ValueError):
            steps.score(data)

    def test_equal_wire_cannot_hide_conflicting_components(self):
        data=matching_study("b")
        call=data[10]["calls"][1]
        for target,field in ((call,"input_hash"),(call,"tools_hash"),
                             (call["projection"],"result"),(call["projection"],"arguments")):
            with patch.dict(target,{field:"f"*64}):
                proof=matched_turn.compare_turns(data)
                self.assertFalse(proof["consistent"])
                self.assertEqual(proof["matched_pairs"],17)
                self.assertEqual(proof["onset"],{})
        for row in data:
            if "task" in row:
                row["calls"][1]["projection"].update(arguments="e"*64,result="7"*64)
        self.assertFalse(matched_turn.compare_turns(data)["consistent"])

    def test_bands_exclude_all_prior_answers(self):
        prior={project.expected(256*b,n) for n in (1,2,4) for b in range(4,33)}
        for seed in (0,117,34782,2**60-1):
            a,b=(greedy.draw(seed,side,matched_turn.STUDY) for side in "ab")
            seen=set()
            answers=set()
            for x,y in zip(a,b,strict=True):
                self.assertEqual(x["tasks"],y["tasks"])
                self.assertEqual(x["order"],list(reversed(y["order"])))
                for t in x["tasks"]:
                    seen.add(t["context"])
                    self.assertTrue(16384<t["context"]<=28672)
                    answers.add(project.expected(t["context"],t["slots"]))
            self.assertEqual(len(seen),18)
            self.assertEqual(len(answers),18)
            self.assertFalse(prior & answers)

class ScriptedBody(unittest.TestCase):
    def test_tool_and_reply_fragments_reach_the_controller(self):
        import time
        from research import turn_fixture as script
        from tests.test_greedy import Buffer
        for n,kind in enumerate(["argument","text"]):
            body=json.dumps(dict(stream=True,input=[],model=project.MODEL))
            _,note=gateway.samples(body)
            note.update(text_events=0,argument_events=0,first_kind=None,projection=None,issue=0)
            start=time.monotonic()
            sink=Buffer()
            tee=gateway.Tee(sink,note,start)
            packet=script.response(1,n)
            head,content=packet.split(b"\r\n\r\n",1)
            tee.write(head+b"\r\nX-Reflow-Queue-Ms: 0.000\r\n\r\n")
            tee.write(content)
            note["elapsed_ms"]=(time.monotonic()-start)*1000
            self.assertEqual(note["first_kind"],kind)
            self.assertEqual(note[kind+"_events"],1)
            self.assertTrue(greedy.valid_call(note))

    def test_pinned_disconnected_client_and_command_projection(self):
        target=Path(__file__).resolve().parents[1]/"evidence/qualification/codex-wire.json"
        self.assertEqual(steps.project.digest(target),"e96b0ac8dea5e1448b72e83f09f3f649bca247e236e117b1124ab69482d4cbdb")
        result=json.loads(target.read_bytes())
        self.assertEqual(result["job"]["head_sha"],result["source"]["head_sha"])
        self.assertEqual(result["source"]["run_attempt"],1)
        self.assertEqual(result["source"]["conclusion"],"success")
        self.assertTrue(result["scripted"])
        self.assertFalse(result["model_inference"] or result["model_credits"])
        self.assertEqual(result["notices"],
                         ["Scripted CLI 0 0 2 issues 0 0 deltas argument text",
                          "Scripted CLI 1 0 2 issues 0 0 deltas argument text",
                          "Scripted request equality 1 1 commands 2 models 0"])
        phases={x["name"]:x["conclusion"] for x in result["job"]["steps"]}
        self.assertEqual(phases["Exercise servers without external network interfaces"],"success")
        self.assertEqual(phases["Restore the exact tested worker set"],"skipped")
