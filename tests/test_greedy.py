"""Exercise the controlled planner path before involving the real Codex client."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from research import agent_steps as agent, greedy, greedy_gateway as gate, project_check as project
from tests.test_agent_steps import rows, encode
from tools import public_trials, qualification, report

SHA="9"*40
IDS={"a":41,"b":42}
REG=dict(revision=SHA,assignments=IDS,registered_ms=13)
ECHO=dict(temperature=0.0,top_p=1.0,max_output_tokens=512)


def controlled(panel):
    seed=greedy.check_registration(REG,SHA,panel,IDS[panel],14)
    draw=greedy.draw(seed,panel)
    with patch.object(agent,"draw",return_value=draw):
        data=rows(panel)
    cfg=data[0]["configuration"]
    cfg.update(study=greedy.STUDY,controls=greedy.CONTROLS,registration=REG,capture_ms=14)
    data[0]["id"]=agent.identity(cfg)
    data[3].update(seed=seed)
    for row in data:
        if "task" in row:
            task=row["request"]
            cmd=agent.identity(" ".join(project.command(task["context"],task["slots"])))
            row["calls"]=[dict(command=cmd,first=i==0,invalid=False,wire=agent.identity([i,cmd]),
                               input_hash=cmd,client_hash=cmd,tools_hash="9"*64,supplied=[],status=200,
                               controls=dict(greedy.CONTROLS),created=dict(ECHO),completed=dict(ECHO),
                               queue_ms=.34,first_ms=100,events=2,max_gap_ms=3,
                               terminal_ms=200,elapsed_ms=220,input_tokens=13,cached_tokens=2,output_tokens=11)
                           for i in range(2)]
    return data


class GateTests(unittest.TestCase):
    def test_first_attempt_both_assignments_before_load(self):
        runs=[dict(id=IDS[p],run_number=100+i,head_sha=SHA,run_attempt=1,event="workflow_dispatch",
                   path=".github/workflows/live.yml",head_repository={"full_name":"nazeeh111/Reflow"},
                   display_title="Disconnected codex-greedy-"+p+" on qwen35-4b") for i,p in enumerate("ab")]
        data=json.dumps(dict(workflow_runs=runs[::-1],total_count=2))
        env=dict(GITHUB_SHA=SHA,GITHUB_RUN_ATTEMPT="1",EXPERIMENT="codex-greedy-b",GITHUB_RUN_ID="42")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,env), \
             patch.object(qualification,"github",side_effect=[json.dumps(dict(workflow_runs=runs[:1],total_count=1)),data]), \
             patch.object(greedy.time,"sleep") as delay, contextlib.redirect_stdout(io.StringIO()):
            path=Path(tmp)/"assignment.json"
            greedy.register(path)
            self.assertEqual(agent.strict_json(path.read_bytes())["assignments"],IDS)
            delay.assert_called_once_with(10)
            os.environ["GITHUB_RUN_ATTEMPT"]="2"
            with self.assertRaises(ValueError):
                greedy.register(path)
        for entry,when in ((REG,13),(dict(REG,revision="1"*40),14),(dict(REG,assignments={"a":41,"b":39}),14)):
            with self.assertRaises(ValueError):
                greedy.check_registration(entry,SHA,"a",41,when)

    def test_shared_tasks_unseen_answers_and_opposite_orders(self):
        old=list(agent.EARLIER)
        for p in "ab":
            f=Path(__file__).resolve().parents[1]/"evidence/agent"/f"codex-steps-{p}.jsonl"
            old.extend((t["context"],t["slots"]) for group in json.loads(f.read_bytes().splitlines()[3])["draw"]
                       for t in group["tasks"])
        for seed in (0,1,13,60,2**60-1):
            a,b=(greedy.draw(seed,p) for p in "ab")
            seen={x for x,_ in old}
            values={project.expected(*x) for x in old}
            for x,y in zip(a,b,strict=True):
                self.assertEqual(x["tasks"],y["tasks"])
                self.assertEqual(x["order"],y["order"][::-1])
                for t in x["tasks"]:
                    c,s=t["context"],t["slots"]
                    self.assertNotIn(c,seen)
                    self.assertNotIn(project.expected(c,s),values)
                    seen.add(c)
                    values.add(project.expected(c,s))

    def test_replay_and_denominators(self):
        data=list(map(controlled,"ab"))
        raw=list(map(encode,data))
        dispatch=dict(revision=SHA,assignments=IDS)
        proof=dict(revision=SHA,review=19,source="1"*40,receipts=[])
        for i,p in enumerate("ab"):
            proof["receipts"].append(dict(**dispatch,archive="disconnected-qwen35-4b-codex-greedy-"+p,
                job=51+i,id=32+i,attempt=1,run=IDS[p],bytes=123,digest="sha256:"+"7"*64,outcome="success",
                file="codex-greedy.jsonl",sha256=hashlib.sha256(raw[i]).hexdigest(),records=len(data[i])))
        result=agent.compare(data,raw=raw,dispatch=dispatch,records=proof)
        self.assertTrue(result["both_passed"])
        self.assertFalse(result["serving_gain"])
        self.assertEqual(result["offers"],72)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"codex-greedy.jsonl"
            path.write_bytes(raw[0])
            stream=io.StringIO()
            report.render(path.parent,stream)
            self.assertEqual(public_trials.observations(stream.getvalue().splitlines(),path.name),raw[0])
        self.assertEqual(result["panels"][1]["stream"]["settings"]["512"]["verified_calls"],36)
        data[0][10]["calls"][1]["wire"]="e"*64
        loss=agent.score(data[0])
        self.assertFalse(loss["qualified"])
        self.assertEqual(loss["stream"]["matched_tasks"]["all_wires"],17)
        data[0][10]["calls"].pop()
        loss=agent.score(data[0])
        self.assertEqual(loss["stream"]["settings"]["512"]["verified_tasks"],17)
        self.assertEqual(loss["metrics"]["512"]["credit"],17)
        data[0][3]["seed"]+=1
        with self.assertRaises(ValueError):
            agent.score(data[0])

    def test_control_and_usage_veto(self):
        data=controlled("a")
        for update in (dict(created={}),dict(completed=dict(ECHO,temperature=True)),
                       dict(controls=dict(greedy.CONTROLS,seed=4)),dict(supplied=["top_p"]),
                       dict(terminal_ms=None),dict(queue_ms=180),dict(output_tokens=513),
                       dict(cached_tokens=14),dict(max_gap_ms=110),dict(status=400),
                       dict(first=False),dict(command=None),dict(elapsed_ms=99000)):
            with self.subTest(change=update), patch.dict(data[10]["calls"][0],update):
                self.assertFalse(greedy.confirmed(data[10]))
        data[10]["counters"].update(responses_completed=1,cancelled=1)
        self.assertFalse(agent.score(data)["qualified"])

    def test_no_unrestricted_gateway(self):
        with patch.dict(os.environ,{"REFLOW_PUBLIC_TEST":"0"}):
            with self.assertRaises(ValueError):
                gate.main()


class Buffer:
    def __init__(self):
        self.data=bytearray()

    def write(self,data):
        self.data.extend(data)

    async def drain(self):
        pass

    def close(self):
        pass


def stream(final="rid",echo=ECHO):
    start=dict(id="rid",status="in_progress",output=[],**ECHO)
    end=dict(id=final,status="completed",output=[],**echo,
             usage=dict(input_tokens=16,output_tokens=2,input_tokens_details=dict(cached_tokens=4)))
    events=[dict(type="response.created",response=start),dict(type="response.function_call_arguments.delta",delta="hidden"),
            dict(type="response.output_text.delta",delta="data"),dict(type="response.completed",response=end)]
    body=b"".join(b"data: "+json.dumps(e).encode().replace(b', "response":',b',\r\ndata: "response":')+b"\r\n\r\n" for e in events)
    return b"".join(f"{len(body[i:i+37]):x}\r\n".encode()+body[i:i+37]+b"\r\n"
                    for i in range(0,len(body),37))+b"0\r\n\r\n"


def request(metadata,tool=False):
    prefix=[dict(role="developer",content=metadata),dict(role="user",content=project.question(1250,1))]
    if tool:
        prefix+=[dict(type="function_call",call_id=metadata,name="exec_command",arguments="{}"),
                 dict(type="function_call_output",call_id=metadata,output="private-"+metadata)]
    return json.dumps(dict(input=prefix,model=project.MODEL,tools=[],stream=True)).encode()


class WireTests(unittest.IsolatedAsyncioTestCase):
    def test_fragmented_event_and_bad_completion(self):
        for body,ok in ((stream(),True),(stream("different"),False),(stream(echo={}),False),
                        (stream(echo=dict(ECHO,temperature=.5)),False),(stream()[:143],False)):
            _,note=gate.samples(request("private"))
            start=time.monotonic()
            buf=Buffer()
            tap=gate.Tee(buf,note,start)
            header=b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nX-Reflow-Queue-Ms: 0.000\r\n\r\n"
            tap.write(header)
            for k in range(0,len(body),5):
                tap.write(body[k:k+5])
            note["elapsed_ms"]=(time.monotonic()-start)*1000
            self.assertEqual(bytes(buf.data),header+body)
            self.assertEqual(greedy.valid_call(note),ok)
            self.assertNotIn("hidden",json.dumps(note))

    async def test_first_request_is_matched_then_live_history(self):
        bodies=[]
        async def connect(host,port):
            reader=asyncio.StreamReader()
            reader.feed_data(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"+stream())
            reader.feed_eof()
            writer=Buffer()
            bodies.append(writer)
            return reader,writer
        group=dict(order=[512,256],tasks=[dict(context=1250,slots=1)])
        with tempfile.TemporaryDirectory() as tmp:
            for i,step in enumerate(group["order"]):
                path=greedy.configure(Path(tmp),group,step)
                with patch.dict(os.environ,{"REFLOW_GREEDY_PLAN":str(path)}):
                    server=gate.Measured(project.MODEL,"magnitude","a"*64,"b"*64,12000,1,connect=connect)
                for tool in (False,True):
                    start=time.monotonic()
                    sent=[False,False]
                    await server.forward(Buffer(),"POST","/v1/responses",request(f"launch-{i}",tool),
                                         start,sent,False,start+90)
                    self.assertEqual(sent,[True,True])
                    note=server.identity["sampling_calls"][-1]
                    self.assertTrue(greedy.valid_call(note))
                    self.assertEqual(note["first"],not tool)
                    self.assertNotIn("private-",json.dumps(note))
                    self.assertNotIn("launch-",json.dumps(note))
            outbound=[bytes(x.data).split(b"\r\n\r\n",1)[1] for x in bodies]
            self.assertEqual(outbound[0],outbound[2])
            self.assertNotEqual(outbound[1],outbound[3])
            self.assertEqual(json.loads(outbound[3])["input"][-1]["output"],"private-launch-1")
            self.assertEqual({k:json.loads(outbound[0])[k] for k in greedy.CONTROLS},dict(ECHO,seed=11))
            _,bad=gate.samples(request("independent",True),gate.PairedPrompts(path))
            self.assertIsNone(bad["command"])


class RecoveryTests(unittest.TestCase):
    def test_sequential_worker_times_must_fit(self):
        data=controlled("a")
        task=data[10]
        self.assertEqual(task["reading"]["elapsed_s"],89)
        for c in task["calls"]:
            c.update(terminal_ms=50000,elapsed_ms=50020)
            self.assertTrue(greedy.valid_call(c))
        self.assertFalse(greedy.confirmed(task))
        result=agent.score(data)
        self.assertFalse(result["qualified"])
        self.assertEqual((result["metrics"]["512"]["correct"],result["metrics"]["512"]["credit"]),(18,17))
        # The second request could have waited behind the first one.
        task["calls"][1].update(queue_ms=12000,first_ms=12500)
        self.assertTrue(greedy.confirmed(task))

    def test_recovered_engine_without_other_workers_reaches_cli_setup(self):
        import subprocess
        import textwrap
        path=Path(__file__).resolve().parents[1]/".github/workflows/live.yml"
        script=path.read_text().split('if [[ "$EXPERIMENT" == "inputs" ]]; then exit 0; fi\n',1)[1]
        checks=textwrap.dedent(script.split("          fi\n          curl ",1)[0])
        self.assertIn("test -x reflow/bin/reflow-engine",checks)
        self.assertIn("test -x reflow/bin/llama-server",checks)
        if os.name!="posix":
            return
        with tempfile.TemporaryDirectory() as tmp:
            worker=Path(tmp)/"reflow/bin/reflow-engine"
            worker.parent.mkdir(parents=True)
            worker.write_text("fixture")
            worker.chmod(0o700)
            def accepted(name):
                # Exercise the post-download worker guards without model transfer.
                env=dict(EXPERIMENT=name,MODEL="qwen35-4b",PATH=os.defpath)
                run=subprocess.run(["bash","-eu","-c",checks+'\necho reached'],cwd=tmp,env=env,
                                   capture_output=True,timeout=30)
                return run.returncode==0 and run.stdout.strip()==b"reached"
            for study in ("codex-steps","codex-greedy","codex-matched"):
                for p in "ab":
                    self.assertTrue(accepted(study+"-"+p))
            self.assertFalse(accepted("smoke"))
            worker.unlink()
            self.assertFalse(accepted("codex-greedy-a"))

    def test_keep_startup_failure_and_successful_sibling(self):
        import zipfile
        def archive(body):
            if body is None:
                return None
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,"w") as z:
                z.writestr("revision.txt",SHA)
                if body:
                    z.writestr("codex-greedy.jsonl",body)
            return stream.getvalue()

        def metadata(panel, outcome, offline):
            run=IDS[panel]
            source=dict(id=run,run_attempt=1,status="completed",conclusion=outcome,head_sha=SHA,
                        event="workflow_dispatch",path=".github/workflows/live.yml",
                        display_title=f"Disconnected codex-greedy-{panel} on qwen35-4b",
                        head_repository=dict(full_name="nazeeh111/Reflow"))
            job=dict(id=run+100,run_attempt=1,run_id=run,head_sha=SHA,name="live",status="completed",
                     conclusion=outcome,steps=[dict(name="Exercise servers without external network interfaces",
                                                    conclusion=offline)])
            return source,job

        def inputs(panel,body):
            raw=archive(body)
            if raw is None:
                return [json.dumps(dict(artifacts=[]))]
            item=dict(id=713,name="disconnected-qwen35-4b-codex-greedy-"+panel,expired=False,
                      size_in_bytes=len(raw),digest="sha256:"+hashlib.sha256(raw).hexdigest())
            return [json.dumps(dict(artifacts=[item])),raw]

        for stage,body,offline in (("registration",None,"skipped"),("model",b"","skipped"),
                                   ("uncertain",None,"failure"),("incomplete",b"partial","failure")):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp, \
                 patch.object(qualification,"assignments",return_value=IDS):
                target=Path(tmp)
                source,job=metadata("a","failure",offline)
                api=[json.dumps(source),json.dumps(dict(jobs=[job])),*inputs("a",body)]
                with patch.object(qualification,"github",side_effect=api), \
                     patch.object(qualification,"job_log",return_value=[]):
                    qualification.summarize(41,SHA,target)
                a=json.loads((target/"run-41.json").read_bytes())["jobs"][0]["unavailable"]
                self.assertEqual((a["run"],a["job"],a["outcome"]),(41,141,"failure"))
                self.assertFalse(a["qualified"])
                self.assertEqual(a["unstarted"],36 if offline=="skipped" else None)
                self.assertEqual(a["unknown"],0 if offline=="skipped" else 36)
                self.assertEqual(a["ledger_bytes"],None if body is None else len(body))
                source,job=metadata("b","success","success")
                buf=encode(controlled("b"))
                (target/"codex-greedy.jsonl").write_bytes(buf)
                log=io.StringIO()
                report.render(target,log)
                api=[json.dumps(source),json.dumps(dict(jobs=[job])),*inputs("b",buf)]
                with patch.object(qualification,"github",side_effect=api), \
                     patch.object(qualification,"check"), \
                     patch.object(qualification,"job_log",return_value=log.getvalue().splitlines()):
                    qualification.summarize(42,SHA,target)
                b=json.loads((target/"run-42.json").read_bytes())["jobs"][0]["trial"]
                self.assertEqual((b["run"],b["job"],b["outcome"]),(42,142,"success"))
                saved=(target/"job-142.jsonl").read_bytes()
                self.assertEqual(saved,buf)
                self.assertEqual(a["planned"]+sum("task" in json.loads(line) for line in saved.splitlines()),72)
                self.assertEqual(a["assignments"],b["assignments"])
                self.assertFalse((target/"job-141.jsonl").exists())
