"""Synthetic errors, fixed clocks and known inputs test the CPU study, without inference."""
from pathlib import Path
from unittest.mock import patch
import copy
import json
import unittest

from tools.live import upstream_control
from research import sampling as s


def report(start=1):
    info=dict(s.SPEC,revision="0"*40,hardware="test",cpu_count=4,
              binaries=dict(s.BINARIES))
    store=dict(kind="host",charged=15,headroom=16,model_bytes=9,context_bytes=2,
               compute_bytes=4,auxiliary_bytes=0,proven_reclaimable=None)
    memory=dict(group_capacity=1,group_places=1,stores=[store])
    cache=dict(sha256="e"*64,bytes=11,count=1)
    data=[dict(configuration=info,id=s.identity(info)),dict(calibrated=cache,seconds=10)]
    ref=dict(completion_tokens=6,prompt_tokens=38,sha256="f"*64)
    for mode in s.MODES:
        rows=[dict(repeat=i//2,passed=True,actual=ref,expected=ref,seconds=2,
                   boundary="decode" if i%2 else "prefill",
                   observed=dict(visible_chunks=2) if i%2 else dict(prefill=256,prompt=1111)) for i in range(6)]
        data.append(dict(integrity=mode,seconds=14,check=dict(passed=True,repeat_count=3,
                         direct_integrity=s.arm(mode).name,results=rows)))
    def reading(t):
        return dict(elapsed_s=t,peak_rss=1<<30,host_ms=dict(n=t*20,min=0,p50=.5,p95=1,p99=2,max=3),
                    rss_complete=True,rss_samples=t*20,max_rss_gap_s=.06,sampler_error=None)
    for i in range(6):
        seed=start+i
        data.append(s.draw(i,seed))
        for reuse,mode in s.schedule(i):
            phases=[]
            tasks=s.workload(seed,reuse)
            for phase in s.PHASES:
                rows=[]
                for job in tasks:
                    n=job["expected"]
                    tool=job["mode"]=="tools"
                    answer=["",[["lookup",{"n":n}]]] if tool else [
                        json.dumps({"n":n}) if job["mode"]=="schema" else str(n),[]]
                    rows.append(dict(id=job["id"],budget_ms=job["budget_ms"],http=200,status="complete",
                         correct=True,answer=answer,output_hash=s.identity(answer),tool_ids=["id"] if tool else [],
                         e2e_ms=500,first_ms=70,dispatch_wait_ms=.4,stream_gaps_ms=[10,5],
                         cached_tokens=0,input_tokens=34,output_tokens=3,native_queue_ms=10,
                         progress=[[1,"preparing"],[2,"queued"],[12,"prefill"],[68,"generating"]],
                         timings=dict(prompt_n=34,cache_n=0,predicted_n=3,prompt_ms=44,
                                      predicted_ms=25,time_to_first_token_ms=65)))
                phases.append(dict(reading(1),phase=phase,rows=rows,arrivals=8,failed=0,late=0,
                                   rejected=0,eligible=True,correct=8,credited=8,on_time=8))
            trial=dict(index=i,stage="sampling",workload_id=s.identity(tasks),failure=None,cost_s=4,
                       name=s.arm(mode).name,settings=vars(s.arm(mode)),phases=phases,memory=[copy.deepcopy(memory) for _ in range(3)],startup_s=1)
            data.append(dict(trial=trial,mode=mode,reuse=reuse,coverage=reading(5),before=cache,after=cache))
    data.append(dict(verified_end=True))
    return data


class Sampling(unittest.TestCase):
    def test_sampling_control_uses_exact_stock_binary_and_no_cli_changes(self):
        observed=[]
        with patch.object(Path,"resolve",lambda self,strict:self):
            for mode in s.MODES[:2]:
                commands=["reflow","--model","f","--prefill-tokens","256"]
                env={"REFLOW_CONVERSATIONS":"1","REFLOW_WORKER_KEY":"test","OTEL_TRACES_SAMPLER":"other"}
                upstream_control(commands,env,mode)
                observed.append((commands,env))
            with self.assertRaises(ValueError):
                upstream_control(["reflow"],{},"reflow")
        self.assertEqual(observed[0][0],observed[1][0])
        self.assertEqual(Path(observed[0][0][0]).name,"stock-magnitude-engine")
        self.assertNotIn("--telemetry",observed[1][0])
        self.assertEqual([r[1] for r in observed],[{},{"OTEL_TRACES_SAMPLER":"always_off"}])

    def test_balanced_order_and_new_bodies_on_both_modes(self):
        self.assertEqual(len(s.previous()),18)
        for enabled in (False,True):
            self.assertEqual({tuple(m for reuse,m in s.schedule(i) if enabled==reuse) for i in range(6)},
                             set(s.ORDERS))
        with patch.object(s.secrets,"randbits",side_effect=[1,10,3]):
            # First used seed, then a repeated request inside the burst.
            self.assertEqual(s.distinct_draw(0,{1}),s.draw(0,3))

    def test_each_offer_and_controls_are_bound_at_readback(self):
        data=report()
        baseline=s.review(data)
        self.assertFalse(baseline["passed"])
        for mode in baseline["comparisons"].values():
            for entry in mode["metrics"].values():
                self.assertEqual((entry["credits"],entry["arrivals"]),(48,48))
        for fault in ("corrupt","wrong arm","counts","sessions","input","dispatch","time","order","metadata"):
            modified=copy.deepcopy(data)
            phase=modified[6]["trial"]["phases"][0]
            if fault=="corrupt":
                phase["rows"][0]["answer"]=["bad",[]]
            if fault=="wrong arm":
                modified[6]["mode"]="reflow"
            if fault=="counts":
                phase["rows"].pop()
            if fault=="sessions":
                modified[2]["check"]["results"][1]["observed"]={"visible_chunks":1}
            if fault=="input":
                modified[5]["wire"][0][2]="c"*64
            if fault=="dispatch":
                phase["rows"][0]["dispatch_wait_ms"]=300
            if fault=="time":
                phase["rows"][0]["first_ms"]=550
            if fault=="order":
                modified[6],modified[7]=modified[7],modified[6]
            if fault=="metadata":
                cfg=modified[0]["configuration"]
                cfg["binaries"]["unsampled"]="f"*64
                modified[0]["id"]=s.identity(cfg)
            with self.assertRaises(ValueError,msg=fault):
                s.review(modified)

    def test_unobserved_offers_and_unreliable_measurements_never_earn_credit(self):
        data=report()
        data[6]["coverage"]["rss_samples"]=3
        measurements=data[7]["trial"]
        measurements.update(startup_s=None,failure="RuntimeError",memory=[])
        for phase in measurements["phases"]:
            rows=[dict(id=r["id"],budget_ms=r["budget_ms"],status="worker_error",correct=False,
                       abort_ms=420) for r in phase["rows"]]
            label=phase["phase"]
            phase.clear()
            phase.update(phase=label,rows=rows,eligible=False,credited=0,failed=8,arrivals=8)
        result=s.review(data)
        cold=result["comparisons"]["disabled-cold"]
        self.assertEqual(cold["metrics"]["default"]["credits"],40)
        observed=cold["metrics"]["unsampled"]
        self.assertEqual(observed["missing"],8)
        self.assertEqual(observed["e2e_ms"]["n"],40)
        self.assertEqual(observed["arrivals"],48)
        self.assertIsNone(cold["changes"]["reflow-unsampled"]["mean_time_saved_ms"]["e2e_ms"]["mean"])
        self.assertFalse(result["passed"])

    def test_usage_failures_are_observations_not_exceptions(self):
        data=report()
        tasks=s.workload(1,False)
        for key,value in (("cached_tokens",3),("cached_tokens",None),("input_tokens",None),
                          ("input_tokens",34.2),("output_tokens",True),("output_tokens",None)):
            phase=copy.deepcopy(data[6]["trial"]["phases"][0])
            row=phase["rows"][0]
            if value is None:
                del row[key]
            else:
                row[key]=value
            graded=s.score_phase(phase,tasks,False,True)
            self.assertEqual(graded["credited"],7)
            stats=s.summarize([graded])
            self.assertEqual((stats["invalid_usage"],stats["incomplete"],stats["arrivals"]),(1,1,8))
            self.assertEqual(stats["tokens_s"]["n"],0)
        phase=copy.deepcopy(data[6]["trial"]["phases"][0])
        del phase["rows"][0]["dispatch_wait_ms"]
        with self.assertRaises(ValueError):
            s.score_phase(phase,tasks,False,True)

    def test_rejected_work_cannot_appear_as_lower_latency(self):
        phase=s.score_phase(report()[6]["trial"]["phases"][0],s.workload(1,False),False,True)
        failed=copy.deepcopy(phase)
        failed["credited"]=0
        for r in failed["rows"]:
            r.update(http=503,status="rejected",e2e_ms=1,correct=False,first_ms=None,credit=0)
        for measurement in s.contrast([phase]*6,[failed]*6)["mean_time_saved_ms"].values():
            self.assertEqual(measurement,dict(matched=0,mean=None,paired_95=None))
        self.assertEqual(s.summarize([failed])["failure_ms"]["n"],8)

    def test_binaries_and_interruption_results_cannot_be_swapped(self):
        first,second=report(),report(21)
        cfg=second[0]["configuration"]
        cfg["binaries"]["reflow"]="9"*64
        second[0]["id"]=s.identity(cfg)
        with self.assertRaisesRegex(ValueError,"executables"):
            s.compare([first,second])
        for r in first[4]["check"]["results"]:
            r.update(expected=dict(r["expected"],sha256="b"*64),actual=dict(r["actual"],sha256="b"*64))
        self.assertFalse(s.review(first)["matched_references"])

    def test_absolute_deadline_interrupts_an_unfinished_terminal_event(self):
        import http.client
        import socket
        import threading
        from research import nvidia
        done=threading.Event()
        entered=threading.Event()
        # No listener or service required. The real HTTP decoder reads the
        # response over a connected pair with no per-read timeout.
        client,peer=socket.socketpair()
        def stalled():
            with peer:
                peer.settimeout(5)
                if peer.recv(16384):
                    peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                                 b"Content-Length: 200\r\n\r\ndata: [DON")
                    entered.set()
                    done.wait(6)
        worker=threading.Thread(target=stalled,daemon=True)
        worker.start()
        try:
            with client,patch.object(http.client.HTTPConnection,"connect",lambda conn:setattr(conn,"sock",client)):
                start=nvidia.CLOCK()
                job=dict(s.workload(1,False)[0],observation_s=.8)
                row=nvidia.request(0,"test",job,start,start)
                self.assertTrue(entered.is_set())
                self.assertEqual(row["status"],"TimeoutError")
                self.assertFalse(row["correct"])
                self.assertLess(row["e2e_ms"],5000)
        finally:
            done.set()
            worker.join(7)

    def test_fragmented_reader_keeps_the_original_deadline_without_socket_shutdown(self):
        import http.client
        import socket
        import threading
        from research import nvidia
        # Exercise status, headers, incomplete chunk framing and incomplete SSE.
        response=b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
        starts=(b"HTTP/1.1 200 ", response+b"X-Test: ",
                response+b"Transfer-Encoding: chunked\r\n\r\n8",
                response+b"Connection: close\r\n\r\ndata: [DON")
        job=dict(s.workload(1,False)[0],observation_s=.8)
        for head in starts:
            done=threading.Event()
            entered=threading.Event()
            client,peer=socket.socketpair()
            def stalled():
                with peer:
                    peer.settimeout(5)
                    try:
                        if peer.recv(16384):
                            peer.sendall(head)
                            entered.set()
                            for _ in range(24):
                                if done.wait(.25):
                                    return
                                peer.sendall(b"1")
                    except OSError:
                        return
            worker=threading.Thread(target=stalled,daemon=True)
            worker.start()
            try:
                with (client,patch.object(http.client.HTTPConnection,"connect",lambda conn:setattr(conn,"sock",client)),
                      patch.object(socket.socket,"shutdown",return_value=None)):
                    start=nvidia.CLOCK()
                    row=nvidia.request(0,"test",job,start,start)
                    self.assertTrue(entered.is_set())
                    self.assertEqual(row["status"],"TimeoutError")
                    self.assertFalse(row["correct"])
                    self.assertGreaterEqual(row["e2e_ms"],750)
                    self.assertLess(row["e2e_ms"],5000)
            finally:
                done.set()
                worker.join(7)
            self.assertFalse(worker.is_alive())

    def test_bounded_reader_accepts_complete_http_and_preserves_a_shorter_idle_limit(self):
        import http.client
        import socket
        from research import nvidia
        job=dict(s.workload(1,False)[0],observation_s=10)
        events=[dict(choices=[dict(index=0,delta=dict(content=str(job["expected"])),finish_reason=None)]),
                dict(choices=[dict(index=0,delta={},finish_reason="stop")]),
                dict(choices=[],usage=dict(prompt_tokens=12,completion_tokens=2,
                                          prompt_tokens_details=dict(cached_tokens=0)))]
        body=b"".join(b"data: "+json.dumps(item).encode()+b"\r\n\r\n" for item in events)+b"data: [DONE]\r\n\r\n"
        for chunked in (False,True):
            client,peer=socket.socketpair()
            with (client,peer,patch.object(http.client.HTTPConnection,"connect",lambda conn:setattr(conn,"sock",client))):
                client.settimeout(3)
                headers=b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: text/event-stream\r\n"
                if chunked:
                    peer.sendall(headers+b"Transfer-Encoding: chunked\r\n\r\n"+f"{len(body):x}".encode()
                                 +b"\r\n"+body+b"\r\n0\r\n\r\n")
                else:
                    peer.sendall(headers+f"Content-Length: {len(body)}\r\n\r\n".encode()+body)
                start=nvidia.CLOCK()
                row=nvidia.request(0,"test",job,start,start)
                self.assertEqual((row["status"],row["correct"],row["input_tokens"],row["output_tokens"]),
                                 ("complete",True,12,2))
        client,peer=socket.socketpair()
        with client,peer,nvidia._DeadlineReader(client,nvidia.CLOCK()+20) as reader:
            peer.sendall(b"ab")
            self.assertEqual(reader.readinto(bytearray(2)),2)
            self.assertTrue(0<client.gettimeout()<=20)
        client,peer=socket.socketpair()
        with client,peer:
            client.settimeout(3)
            with nvidia._DeadlineReader(client,nvidia.CLOCK()+20) as reader:
                peer.sendall(b"a")
                self.assertEqual(reader.readinto(bytearray(2)),1)
                self.assertEqual(client.gettimeout(),3)

    def test_otherwise_positive_comparison_needs_prepared_workers_and_actual_capacity(self):
        panels=[report(),report(14)]
        for data in panels:
            for t in data:
                if t.get("mode") not in ("default","unsampled"):
                    continue
                trial=t["trial"]
                trial["cost_s"]=29
                t["coverage"].update(elapsed_s=30,rss_samples=600)
                t["coverage"]["host_ms"]["n"]=600
                for phase in trial["phases"]:
                    phase.update(elapsed_s=13,rss_samples=260,credited=7,on_time=7,late=1)
                    phase["host_ms"]["n"]=260
                    phase["rows"][0]["e2e_ms"]=12300
        self.assertTrue(s.compare(panels)["passed"])
        example=panels[0][6]["trial"]["memory"]
        self.assertTrue(s.capacity(example))
        for bad in (None,[],[{}]*3,example[1:],[dict(example[0],group_capacity=2)]*3,
                    [dict(example[0],group_places=True)]*3,[dict(example[0],stores=[])]*3):
            self.assertFalse(s.capacity(bad))
        for row in example:
            row.clear()
        self.assertFalse(s.review(panels[0])["passed"])
        for data in panels:
            config=data[0]["configuration"]
            config["binaries"].update(default="0"*64,unsampled="0"*64)
            data[0]["id"]=s.identity(config)
        with self.assertRaisesRegex(ValueError,"worker"):
            s.compare(panels)

    def test_delayed_done_does_not_convert_a_timeout_into_a_completion(self):
        import http.client
        from unittest.mock import MagicMock
        from research import nvidia
        now=[0]
        def events(response):
            now[0]=179.5
            yield dict(choices=[dict(index=0,delta=dict(content="42"))])
            now[0]=359.0
            yield "[DONE]"
        client=MagicMock(timeout=180,sock=None)
        response=client.getresponse.return_value
        response.status=200
        response.getheader.return_value=None
        with patch.object(http.client,"HTTPConnection",return_value=client), \
             patch.object(nvidia,"sse",events),patch.object(nvidia,"CLOCK",lambda:now[0]):
            row=nvidia.request(0,"test",s.workload(1,False)[0],0,0)
        self.assertEqual(row["e2e_ms"],359000)
        self.assertEqual(row["status"],"TimeoutError")
        self.assertFalse(row["correct"])


class ObservedSampling(unittest.TestCase):
    def test_recompute_every_record_and_contrast(self):
        folder=Path(__file__).resolve().parents[1]/"evidence/serving"
        counts={mode:[0]*4 for mode in s.MODES}
        wrong=[]
        draws=set()
        for study in ("sampling-a","sampling-b"):
            data=s.read(folder/(study+".jsonl"))
            report=s.review(data)
            self.assertEqual(report,s.strict_json((folder/(study+"-summary.json")).read_bytes()))
            self.assertTrue(report["matched_references"])
            self.assertFalse(report["passed"])
            for group in report["comparisons"].values():
                for mode,values in group["metrics"].items():
                    self.assertEqual((values["eligible"],values["rejected"],values["incomplete"]),(6,0,0))
                    for n,k in enumerate(("arrivals","credits","late","correct")):
                        counts[mode][n]+=values[k]
            for entry in data:
                if "draw" in entry:
                    seed=entry["seed"]
                    for h in sum(entry["wire"],[]):
                        self.assertNotIn(h,draws)
                        draws.add(h)
                if "trial" not in entry:
                    continue
                self.assertEqual(entry["before"],data[1]["calibrated"])
                self.assertEqual(entry["after"]["bytes"],entry["before"]["bytes"])
                self.assertEqual(entry["after"]["count"]-entry["before"]["count"],int(entry["mode"]=="reflow"))
                for phase in entry["trial"]["phases"]:
                    for r in phase["rows"]:
                        if not r["correct"]:
                            self.assertEqual((study,seed,entry["reuse"],r["id"],r["answer"],r["cached_tokens"]),
                                             ("sampling-b",2685594352523877604,False,0,["69",[]],0))
                            wrong.append((entry["mode"],phase["phase"]))
        self.assertEqual(len(draws),192)
        self.assertCountEqual(wrong,[("reflow","cold"),("reflow","warm"),("unsampled","warm")])
        self.assertEqual(counts,dict(default=[384,167,217,384],unsampled=[384,202,182,383],
                                     reflow=[384,200,184,382]))
