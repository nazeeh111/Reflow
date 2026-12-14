"""Transcript fixtures test scoring only. They never enter a hardware result."""
from pathlib import Path
import json
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research import structured_agent as s
from tests.test_code_tasks import event, simulated


class Structured(unittest.TestCase):
    def test_no_extra_text_arguments_or_missing_tool_work(self):
        read,run,_,stop=simulated(0,s.PILOT)
        answer=s.expected(s.code.generate(0,s.PILOT)[-1])
        exact=json.dumps(answer)
        def task(text,actions=(read,run)):
            fields=s.evidence("\n".join([*actions,event("agent_message",text=text),stop]),0,s.PILOT)
            return dict(fields,exit=0,unchanged=True,isolated=True,session_stable=True)
        self.assertTrue(s.code.correct(task(exact)))
        for actions in ((read,),(run,),()):
            self.assertFalse(s.code.correct(task(exact,actions)))
        for out in (exact+" OK",json.dumps(dict(answer,operator="<=")),json.dumps(dict(answer,ticket=0)),
                    json.dumps(dict(answer,other="ok")),exact.replace("{",'{"ticket":"fake",'),"{}"):
            self.assertFalse(s.code.correct(task(out)))
        self.assertNotIn(answer["ticket"],json.dumps(task(exact)))

    def test_cli_argument_and_temporary_schema(self):
        read,run,_,stop=simulated(0,s.PILOT)
        answer=s.expected(s.code.generate(0,s.PILOT)[-1])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            folder=s.private_dir(root/"case")
            client=s.private_dir(root/"client")
            s.code.prepare(folder,0,s.PILOT)
            binary=Path(sys.executable)
            digest=s.digest(binary)
            status=dict(model=s.MODEL,sha256=s.WEIGHTS,session="synthetic",worker_sha256="b"*64)
            checks=[dict(status,counters=dict(responses_started=n,responses_completed=n)) for n in (0,2)]
            observed=[]
            def launch(args,**kwargs):
                path=Path(args[args.index("--output-schema")+1])
                self.assertFalse(path.is_relative_to(folder))
                self.assertEqual(json.loads(path.read_text()),s.SCHEMA)
                self.assertEqual(args[-2:],["--",s.QUESTION])
                self.assertNotIn(answer["ticket"],str(args))
                observed.append(path)
                final=event("agent_message",text=json.dumps(answer))
                return SimpleNamespace(returncode=0,stdout="\n".join([read,run,final,stop]))
            with (patch.object(s.code,"CODEX",digest),patch.object(s.code,"isolation",return_value=True),
                  patch.object(s.Library,"load",return_value=dict(sha256=s.WEIGHTS)),
                  patch.object(s.code,"status_at",side_effect=checks),
                  patch.object(s.code.subprocess,"run",side_effect=launch)):
                result=s.code.exercise(root,s.MODEL,1754,binary,root,30,trusted_sha256=digest,
                    fixed_case=(folder,0,s.PILOT),client_home=client,ticket_only=False,
                    question=s.QUESTION,schema=s.SCHEMA,parse=s.evidence)
            self.assertTrue(result["correct"])
            self.assertFalse(observed[0].exists())

    def test_preserves_schema_and_live_tool_results_on_reuse(self):
        msg=dict(model=s.MODEL,tools=[],input=[dict(role="user",content=s.QUESTION)])
        cond=dict(msg,text=dict(format=s.FORMAT))
        for a,b in ((cond,msg),(msg,cond)):
            freeze=s.Start()
            self.assertEqual(freeze.apply(a,True),a)
            self.assertEqual(freeze.apply(b,True),b)
            history=dict(b,input=b["input"]+[dict(type="function_call_output",call_id="x",output="Y")])
            self.assertEqual(freeze.apply(history,False),history)
            self.assertEqual(freeze.records[0]["base_sha256"],freeze.records[1]["base_sha256"])
            self.assertNotEqual(freeze.records[1]["base_sha256"],freeze.records[2]["base_sha256"])

    def test_retained_rejections_and_timeouts(self):
        folder=Path(__file__).resolve().parents[1]/"evidence"/"agent"
        data=list(map(s.strict_json,(folder/"codex-structured-pilot.jsonl").read_bytes().splitlines()))
        self.assertEqual(data[0]["configuration"]["cpu_count"],4)
        report=s.review(data)
        self.assertEqual(report,s.strict_json((folder/"codex-structured-pilot-summary.json").read_bytes()))
        self.assertEqual([r["result"]["exit"] for r in data[3]["rows"]],["timeout","timeout"])
        self.assertEqual([r["result"]["responses_completed"] for r in data[3]["rows"]],[39,41])
        self.assertEqual([r["http"] for r in report["rows"]],[[200]*40,[200]*42,[400],[400]])
        self.assertTrue(report["first_matched"])
        for r in report["rows"]:
            self.assertEqual((r["credited"],r["format_verified"]),(0,True))
