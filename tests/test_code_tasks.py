"""Run only generated fixture code. Simulated Codex transcripts never count as trials."""
import copy
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research import code_tasks as code
from tools.report import render


def event(kind,**kwargs):
    return json.dumps(dict(type="item.completed",item=dict(type=kind,**kwargs)))


def simulated(i,seed):
    files,_,_,lines,answer=code.generate(i,seed)
    read=event("command_execution",command="cat limits.py",exit_code=0,
                aggregated_output=files["limits.py"])
    run=event("command_execution",command="/bin/bash -lc 'python3 -B check.py'",exit_code=0,
               aggregated_output="\n".join(lines))
    final=event("agent_message",text=answer)
    return read,run,final,json.dumps({"type":"turn.completed"})


def transcript(rows,i=0,seed=127):
    return dict(**code.evidence("\n".join(rows),i,seed),exit=0,unchanged=True,session_stable=True,
                isolated=True,responses_started=2,responses_completed=2)


def sample():
    cfg=dict(code.SPEC,revision="a"*40,hardware="fixture",cpu_count=4,
             binaries=dict(stock="a"*64,reflow="b"*64))
    cache=dict(count=4,bytes=1024,sha256="f"*64)
    data=[dict(configuration=cfg,id=code.identity(cfg)),dict(calibrated=cache,seconds=1)]
    for i in range(code.ROUNDS):
        seed=12300+i
        inputs=code.identity(code.generate(i,seed)[0])
        data.append(dict(code_draw=i,seed=seed,input_sha256=inputs))
        for mode in code.order(i):
            task=transcript(simulated(i,seed),i,seed)
            task.update(input_sha256=inputs,worker_sha256=cfg["binaries"][mode],correct=True)
            reading=dict(rss_complete=True,sampler_error=None,max_rss_gap_s=.05,rss_samples=180,
                         rss=1000000,host=dict(p99=1,n=180))
            call=dict(status=200,outputs=7,hits=0,inputs=55,wire_sha256="6"*64,queue_ms=1,
                      elapsed_ms=1000,first_ms=10)
            rows=[copy.deepcopy(dict(phase=k,budget=v,elapsed=5,result=task,reading=reading,
                        calls=[call,dict(call,wire_sha256="7"*64)],eligible=True,correct=True,credit=1))
                  for k,v in code.BUDGET.items()]
            data.append(dict(run=mode,index=i,rows=rows,initial_cache=cache,final_cache=cache,failure=None))
    return data+[dict(verified_end=True)]


class CodingTasks(unittest.TestCase):
    def test_invalid_terminal_event_preserves_the_failed_offer(self):
        self.check_invocation(failed=True)

    def test_private_ephemeral_profile_survives_normal_umask(self):
        self.check_invocation(failed=False)

    def check_invocation(self,*,failed):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            case=code.private_dir(home/"case")
            code.prepare(case,0,127)
            client=code.private_dir(home/"client")
            secret=code.token(client)
            binary=Path(sys.executable).resolve()
            trusted=code.digest(binary)
            status=dict(model=code.MODEL,sha256=code.WEIGHTS,worker_sha256="c"*64,session="temporary")
            checks=[dict(status,counters=dict(responses_started=n,responses_completed=n)) for n in (0,2)]
            profiles=[]
            def cli(args,*,env,cwd,**opts):
                profile=Path(env["CODEX_HOME"]).parent
                profiles.append(profile)
                self.assertEqual(cwd,case)
                self.assertIn("--json",args)
                self.assertNotIn(secret,str(args))
                self.assertEqual(env["REFLOW_AGENT_TOKEN"],secret)
                if os.name=="posix":
                    self.assertEqual(stat.S_IMODE((profile/"server.key").stat().st_mode),0o600)
                if failed:
                    return SimpleNamespace(returncode=1,stdout=json.dumps({"type":"turn.failed"}))
                return SimpleNamespace(returncode=0,stdout="\n".join(simulated(0,127)))
            mask=os.umask(0o022)
            try:
                with (patch.object(code,"CODEX",trusted),patch.object(code,"isolation",return_value=True),
                      patch.object(code.Library,"load",return_value=dict(sha256=code.WEIGHTS)),
                      patch.object(code,"status_at",side_effect=checks),
                      patch.object(code.subprocess,"run",side_effect=cli)):
                    outcome=code.exercise(home,code.MODEL,9527,binary,home,30,trusted_sha256=trusted,
                                          fixed_case=(case,0,127),client_home=client,ticket_only=False)
            finally:
                os.umask(mask)
            if failed:
                self.assertEqual(outcome,dict(correct=False,error="InvalidCodexEvents"))
            else:
                self.assertTrue(outcome["correct"])
                self.assertEqual(outcome["responses_completed"],2)
            self.assertEqual(len(profiles),1)
            self.assertFalse(profiles[0].exists())
            self.assertEqual(code.token(client),secret)

    def test_no_inference_has_no_interval(self):
        data=sample()
        for trial in data:
            for row in trial.get("rows",[]):
                row.update(calls=[],result=dict(correct=False,error="ValueError"),correct=False,credit=0)
        report=code.review(data)
        self.assertFalse(report["comparison_available"])
        for phase in report["phases"].values():
            self.assertIsNone(phase["paired_95"])
            for arm in code.MODES:
                self.assertEqual(phase[arm]["arrivals"],8)
                self.assertEqual(phase[arm]["unavailable"],8)
                self.assertEqual(phase[arm]["harness_errors"],8)
                self.assertEqual(phase[arm]["with_output"],0)

    def test_real_reproducer_and_repair_discriminate_all_operators(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(code.ROUNDS):
                root=Path(tmp)/str(i)
                root.mkdir()
                files,corrected,_,lines,answer=code.generate(i,1403+i)
                self.assertEqual(code.prepare(root,i,1403+i),code.identity(files))
                self.assertTrue(code.unchanged(root,files))
                self.assertNotEqual(files["limits.py"],corrected)
                self.assertEqual(answer.split("/")[-1],code.OPS[i%4])
                self.assertNotIn(lines[1],files["check.py"])
                self.assertNotIn(answer,code.QUESTION)
                (root/"extra.txt").write_text("modified")
                self.assertFalse(code.unchanged(root,files))
        for i in range(4):
            self.assertNotEqual(code.order(i),code.order(i+4))

    def test_answer_alone_or_late_tool_execution_is_insufficient(self):
        read,run,final,end=simulated(0,127)
        self.assertTrue(code.correct(transcript([read,run,final,end])))
        for sequence in ([final,end],[read,run,final],[read,final,run,end],[run,final,end],
                         [read,run.replace("python3 -B check.py","cat check.py"),final,end],
                         [read,run.replace('"exit_code": 0','"exit_code": 1'),final,end]):
            self.assertFalse(code.correct(transcript(sequence)))
        for extra in (end,final,json.dumps({"type":"turn.failed"})):
            with self.assertRaises(ValueError):
                transcript([read,run,final,end,extra])
        for k in ("unchanged","session_stable","isolated"):
            self.assertFalse(code.correct(dict(transcript([read,run,final,end]),**{k:False})))

    def test_all_offers_kept_and_checked(self):
        log=sample()
        # Deadline, refusal, bad ground truth and missing telemetry stay distinct.
        late=log[4]["rows"][0]
        late.update(elapsed=91,credit=0)
        failure=log[4]["rows"][1]
        failure["calls"][0].update(status=429)
        failure.update(correct=False,credit=0)
        report=code.review(log)
        self.assertTrue(report["comparison_available"])
        self.assertEqual(report["phases"]["cold"]["reflow"]["correct"],8)
        self.assertEqual(report["phases"]["cold"]["reflow"]["credits"],7)
        self.assertEqual(report["phases"]["warm"]["reflow"]["rejected_calls"],1)
        self.assertEqual(report["phases"]["warm"]["lost_correct"],1)
        self.assertEqual(report["phases"]["warm"]["first_wire"],{"same":8,"pairs":8})
        self.assertFalse(report["serving_gain"])
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/"code-tasks.jsonl").write_bytes(b"".join(json.dumps(d).encode()+b"\n" for d in log))
            out=io.StringIO()
            render(folder,out)
            self.assertIn("END_LEDGER code-tasks.jsonl 27",out.getvalue())

    def test_tampering_with_the_draw_or_execution_fails(self):
        for tamper in (lambda d:d[2].update(seed=9543),
                       lambda d:d[3]["rows"][0]["result"].update(unchanged=False),
                       lambda d:d[3]["rows"][0]["result"]["commands"][1].update(ok=False),
                       lambda d:d[3]["rows"][0]["calls"][0].update(wire_sha256="f"*64),
                       lambda d:d[3]["rows"][1]["reading"].update(rss_complete=False),
                       lambda d:d[-1].update(verified_end=False)):
            data=sample()
            tamper(data)
            with self.assertRaises(ValueError):
                code.review(data)

    def test_examples_change_only_the_task_and_keep_a_single_worker(self):
        from research.codex_pairs import with_check, implementation
        sample_msg=dict(input=[dict(role="user",content=code.QUESTION),
                               dict(type="function_call_output",output="test evidence")])
        altered=with_check(sample_msg,code.QUESTION,code.FORMAT)
        self.assertEqual(altered["input"][0]["content"],code.QUESTION+" "+code.FORMAT)
        self.assertEqual(altered["input"][1],sample_msg["input"][1])
        self.assertNotIn(code.FORMAT,sample_msg["input"][0]["content"])
        self.assertEqual({implementation(m) for m in code.QUALITY},{"reflow"})
        self.assertEqual(code.FrozenStart(code.QUESTION,code.FORMAT).instruction,code.FORMAT)
        data=sample()
        cfg=data[0]["configuration"]
        digest=cfg["binaries"]["reflow"]
        cfg.update(binaries=dict.fromkeys(code.QUALITY,digest),examples_sha256=code.sha(code.FORMAT))
        data[0]["id"]=code.identity(cfg)
        for trial in data:
            if "run" not in trial:
                continue
            changed=trial["run"]=="reflow"
            trial["run"]="checked" if changed else "plain"
            for row in trial["rows"]:
                row["result"].update(worker_sha256=digest)
                for call in row["calls"]:
                    call["before_instruction"]=call["wire_sha256"]
                    if changed:
                        call["wire_sha256"]=code.sha(call["wire_sha256"]+"example")
                    call["request"]=call["wire_sha256"]
        result=code.review(data)
        for phase in result["phases"].values():
            self.assertEqual(phase["first_before_examples"],dict(pairs=8,same=8))
            self.assertEqual(phase["first_wire"],dict(pairs=8,same=0))
            self.assertTrue(phase["comparison_available"])
            self.assertEqual(phase["checked"]["expected_prefix"],8)
            self.assertEqual(phase["plain"]["credits"],8)
        for change in (lambda x:x[4]["rows"][0]["calls"][0].update(before_instruction="a"*64),
                       lambda x:x[4]["rows"][0]["calls"][1].update(request="7"*64),
                       lambda x:x[3]["rows"][0]["result"].update(full_answer_present=False),
                       lambda x:x[4]["rows"][0]["result"].update(worker_sha256="f"*64)):
            altered=copy.deepcopy(data)
            change(altered)
            with self.assertRaises(ValueError):
                code.review(altered)

    def test_startup_jobs_cannot_earn_credit_or_define_an_interval(self):
        root=Path(__file__).resolve().parents[1]/"evidence/serving"
        seen=set()
        for i in (1,2):
            rows=list(map(json.loads,(root/f"code-startup-{i}.jsonl").read_bytes().splitlines()))
            seen.update(d["input_sha256"] for d in rows if "code_draw" in d)
            result=code.review(rows)
            self.assertEqual(result,json.loads((root/f"code-startup-{i}-summary.json").read_bytes()))
            self.assertFalse(result["comparison_available"])
            for phase in result["phases"].values():
                self.assertIsNone(phase["paired_95"])
                for arm in code.MODES:
                    self.assertEqual([phase[arm][k] for k in ("arrivals","harness_errors","api_calls","credits")],
                                     [8,8,0,0])
        self.assertEqual(len(seen),16)


    def test_live_records_keep_incomplete_outputs_and_offers(self):
        root=Path(__file__).resolve().parents[1]/"evidence/serving"
        for i in (1,2):
            rows=list(map(json.loads,(root/f"code-{i}.jsonl").read_bytes().splitlines()))
            result=code.review(rows)
            self.assertEqual(result,json.loads((root/f"code-{i}-summary.json").read_bytes()))
            self.assertFalse(result["serving_gain"])
            self.assertEqual(result["comparison_available"],i==1)
            attempts=[r for d in rows for r in d.get("rows",[])]
            self.assertEqual(len(attempts),32)
            self.assertTrue(all(r["calls"] and r["eligible"] and not r["correct"] for r in attempts))
            self.assertEqual(sum(len(r["calls"]) for r in attempts),110 if i==1 else 242)
            self.assertEqual(sum(r["result"].get("exit")=="timeout" for r in attempts),0 if i==1 else 5)
            self.assertEqual(sum("error" in r["result"] for r in attempts),0 if i==1 else 3)
            for phase in result["phases"].values():
                self.assertEqual(phase["first_wire"],dict(pairs=8,same=8))
                self.assertEqual(phase["all_wire"],dict(pairs=8,same=0))
                self.assertEqual(phase["paired_95"],[0,0] if i==1 else None)


class CommandEvidence(unittest.TestCase):
    def test_literal_script_name_and_executable_must_match(self):
        read,run,final,end=simulated(0,127)
        def test_call(command):
            call=json.loads(run)
            call["item"]["command"]=command
            data=transcript([read,json.dumps(call),final,end])
            self.assertEqual(data["command_check"],"simple-argv-v2")
            return code.correct(data)
        for command in ("python3 -B check.py", "/bin/bash -lc 'cat limits.py && python3 -B ./check.py'",
                        "ls; /usr/bin/python3 -B check.py", "cat limits.py\npython3 -B check.py"):
            self.assertTrue(test_call(command),command)
        for command in ("python3 -B check.py.bak","cat check.py # python3 -B check.py",
                        "echo python3 -B check.py","python3 -B check.py x",
                        "/bin/sh -c 'true # python3 -B check.py'","echo 'python3 -B check.py'",
                        "exit 0; python3 -B check.py","python3 -B check.py || true","python3 -B check.py.txt"):
            self.assertFalse(test_call(command),command)
        self.assertFalse(code.saw_source(code.simple_commands("echo limits.py")))
        self.assertFalse(code.saw_source(code.simple_commands("cat limits.py.bak")))
