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
    def test_private_ephemeral_profile_survives_normal_umask(self):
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
