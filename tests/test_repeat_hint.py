import asyncio
import copy
import json
from pathlib import Path
import unittest

from reflow.guidance import REPEAT_HINT, REPEAT_WORKERS, repeat_profile, repeat_turn
from reflow.models import CATALOG
from reflow.plan import Workload
from reflow.protocols import PATHS
from reflow.server import Gateway
from research import repeat_calls as study


class ShortCalls(unittest.IsolatedAsyncioTestCase):
    def test_exact_deployment(self):
        self.assertEqual(REPEAT_WORKERS,study.first.WORKERS)
        self.assertEqual(REPEAT_HINT,study.pilot.INSTRUCTIONS["repeat"])
        info=CATALOG["qwen35-08b"]
        for os,sha in REPEAT_WORKERS.items():
            w=Workload(4096,1,256)
            self.assertTrue(repeat_profile(os,sha,info,w,"cpu"))
            for wrong in [("linux",sha,info,w,"cpu"),(os,"a"*64,info,w,"cpu"),
                          (os,sha,dict(info,engine="llama"),w,"cpu"),(os,sha,CATALOG["qwen35-4b"],w,"cpu"),
                          (os,sha,info,w,"metal"),(os,sha,info,Workload(1024),"cpu"),
                          (os,sha,info,Workload(4096,2),"cpu"),(os,sha,info,Workload(4096,1,128),"cpu")]:
                self.assertFalse(repeat_profile(*wrong))

    async def test_bypass_for_user_context_long_input_and_unsupported_modes(self):
        for api,path in PATHS.items():
            obj=study.pilot.body(api,"original","before")
            unchanged=copy.deepcopy(obj)
            guided=repeat_turn(path,obj)
            self.assertIsNotNone(guided)
            self.assertEqual(obj,unchanged)
            for change in (dict(system="caller"),dict(instructions="caller"),dict(output_config={}),
                           dict(response_format={}),dict(text={}),dict(tool_choice="auto"),dict(stream=False),
                           dict(temperature=.1),dict(temperature=False),dict(stop="Stop"),
                           dict(max_tokens=4096),dict(max_output_tokens=4096),dict(tools=[]),dict(tools=[None]),
                           dict(tool_choice="none"),dict(parallel_tool_calls=False),dict(tools=obj["tools"]*2)):
                alt=dict(obj,**change)
                self.assertIsNone(repeat_turn(path,alt))
            full=json.dumps(obj).encode()
            self.assertLess(len(full),1024)
            self.assertEqual(await self.forward(path,obj,pad=1024-len(full)),guided)
            self.assertEqual(await self.forward(path,obj,pad=1025-len(full)),obj)
            other=copy.deepcopy(obj)
            tool=other["tools"][0]
            schema=tool.get("function",tool)["input_schema" if api=="messages" else "parameters"]
            schema["additionalProperties"]=0
            self.assertIsNone(repeat_turn(path,other))
            schema["additionalProperties"]=False
            schema["properties"]["n"]["type"]="string"
            self.assertEqual(await self.forward(path,other),other)
            self.assertEqual(await self.forward(path,obj,header="X-Reflow-Tool-Hint: off\r\n"),obj)
            self.assertEqual(await self.forward(path,obj,engine="llama"),obj)
            long=study.pilot.body(api,"original","before","Data. "*1780+"Read the last entry.")
            self.assertEqual(await self.forward(path,long),long)
            if api=="responses":
                nested=dict(obj,tools=[dict(type="namespace",name="functions",tools=obj["tools"])])
                self.assertEqual(await self.forward(path,nested),obj)
                self.assertIsNone(repeat_turn(path,dict(obj,input=[dict(role="user",content="x")])))
            else:
                self.assertIsNone(repeat_turn(path,dict(obj,messages=obj["messages"]*2)))
                self.assertIsNone(repeat_turn(path,dict(obj,messages=[dict(role="system",content="x")])))
            if api=="messages":
                for extra in ({"disable_parallel_tool_use":True},{"name":"unrelated"},{"type":"auto"}):
                    self.assertIsNone(repeat_turn(path,dict(obj,tool_choice=dict(obj["tool_choice"],**extra))))
                self.assertEqual(guided,repeat_turn("/anthropic"+path,obj))
                self.assertEqual(guided,repeat_turn(path+"/count_tokens",obj))

    async def test_real_forwarded_requests_match_every_experimental_pair(self):
        root=Path(__file__).resolve().parents[1]/"evidence"/"serving"
        from research import linux_calls
        seeds={(151,False)}
        for src in sorted(root.glob("repeat-*-?.jsonl")):
            seeds.add((json.loads(src.read_bytes().splitlines()[1])["seed"],"linux" in src.name))
        for seed,linux in seeds:
            for panel in "ab":
                jobs=list(linux_calls.jobs(seed,panel) if linux else study.all_cases(seed,panel))
                for i in range(0,len(jobs),2):
                    if i%10==0:
                        await asyncio.sleep(0)
                    pair=dict((t["variant"],body) for t,body in jobs[i:i+2])
                    path=PATHS[jobs[i][0]["api"]]
                    original,expected=pair["isolated"],pair["repeat"]
                    if "cache_salt" in expected:
                        expected["cache_salt"]=original["cache_salt"]
                    self.assertEqual(await self.forward(path,original),expected)
                    self.assertEqual(await self.forward(path,original,enabled=False),original)
                    self.assertEqual(await self.forward(path,expected),expected)

    def test_separate_instruction_requires_the_exact_linux_profile(self):
        from reflow import guidance
        from research import hint_check
        cfg=hint_check.GUIDANCE
        self.assertEqual(guidance.SEPARATE_HINT,cfg["hints"]["separate"])
        self.assertEqual(guidance.LINUX_WORKER,cfg["worker"])
        profile=dict(platform="linux",worker=cfg["worker"],info=CATALOG["qwen35-08b"],
                     workload=Workload(4096,1,256),device="cpu",tuning_seconds=2)
        self.assertEqual(guidance.tool_hint(**profile),"separate")
        for change in (dict(platform="win32"),dict(platform="darwin"),dict(worker="b"*64),
                       dict(device="cuda"),dict(threads=1),dict(batch_threads=4),dict(tuning_seconds=None),
                       dict(tuning_seconds=3),dict(tuning_seconds=2.0),dict(workload=Workload(4096,2)),
                       dict(workload=Workload(2048)),dict(workload=Workload(4096,1,128)),
                       dict(info=CATALOG["qwen35-4b"]),dict(info=dict(profile["info"],engine="llama"))):
            self.assertIsNone(guidance.tool_hint(**dict(profile,**change)),change)
        for os,sha in REPEAT_WORKERS.items():
            self.assertEqual(guidance.tool_hint(**dict(profile,platform=os,worker=sha)),"repeat")

    async def test_forwarding_recreates_both_linux_panels_and_respects_opt_out(self):
        from research import hint_check
        from research.measure import identity
        root=Path(__file__).resolve().parents[1]/"evidence"/"serving"
        count=0
        for panel in "ab":
            data=(root/f"guidance-{panel}.jsonl").read_bytes().splitlines()
            seed=json.loads(data[1])["seed"]
            for _,entries in hint_check.blocks(seed,panel,True):
                for i in range(0,len(entries),3):
                    if count%8==0:
                        await asyncio.sleep(0)
                    group={v["variant"]:(v,b) for v,b in entries[i:i+3]}
                    desc,original=group["base"]
                    path=PATHS[desc["api"]]
                    receipt,expected=group["separate"]
                    self.assertEqual(receipt["request_id"],identity(expected))
                    if "cache_salt" in expected:
                        expected=dict(expected,cache_salt=original["cache_salt"])
                    self.assertEqual(await self.forward(path,original,variant="separate"),expected)
                    self.assertEqual(await self.forward(path,original,variant="separate",
                                                        header="X-Reflow-Tool-Hint: off\r\n"),original)
                    self.assertEqual(await self.forward(path,expected,variant="separate"),expected)
                    count+=1
        self.assertEqual(count,360)
        for api,path in PATHS.items():
            original=study.pilot.body(api,"original","before")
            self.assertEqual(await self.forward(path,original,variant="separate",pad=1024),original)
            self.assertEqual(await self.forward(path,original,variant="unknown"),original)
            self.assertEqual(await self.forward(path,original,variant="separate",engine="llama"),original)
            if api=="responses":
                body=dict(original,instructions="caller's instructions")
            elif api=="messages":
                body=dict(original,system="caller's instructions")
            else:
                body=dict(original,messages=[dict(role="system",content="caller's instructions"),*original["messages"]])
            self.assertEqual(await self.forward(path,body,variant="separate"),body)

    async def forward(self,path,obj,enabled=True,engine="magnitude",header="",pad=0,variant="repeat"):
        server=Gateway("qwen35-08b",engine,"a"*64,"b"*64,1234,1,identity=dict(repeat_hint=enabled,tool_hint=variant))
        body=json.dumps(obj).encode()+b" "*pad
        r=asyncio.StreamReader()
        line=(f"POST {path} HTTP/1.1\r\nAuthorization: Bearer {'a'*64}\r\n{header}"
              f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n")
        r.feed_data(line.encode()+body)
        r.feed_eof()
        return json.loads((await server.request(r))[2])
