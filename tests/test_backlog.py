import asyncio
import copy
from itertools import product
import json
from pathlib import Path
import time
import unittest

from research import backlog as b, backlog_live as live
from tests.test_sampling import report


def fixture(start=1):
    base=report(start)
    cfg=dict(live.SPEC,revision="7"*40,hardware="fixture",cpu_count=4)
    data=[dict(configuration=cfg,id=live.identity(cfg)),base[1],base[4]]
    def reading(rec,seconds):
        rec.update(elapsed_s=seconds,rss_samples=20*seconds)
        rec["host_ms"]["n"]=20*seconds
    for i,policies in enumerate(live.ORDERS):
        pos=5+i*7
        entry=live.draw(i,start+i)
        data.append(entry)
        work=live.workload(entry["seed"])
        for policy in policies:
            item=copy.deepcopy(next(x for x in base[pos+1:pos+7] if not x["reuse"] and x["mode"]=="reflow"))
            item["order"]=policy
            item.pop("mode")
            item.pop("reuse")
            t=item["trial"]
            t.update(stage="backlog",workload_id=live.identity(work),cost_s=60)
            reading(item["coverage"],61)
            for p in t["phases"]:
                reading(p,28)
                p.update(drained=True,free=1,
                         counter_delta=dict(rejected=0,queued=0,active=0,cancelled=0,responses_started=0,
                                            responses_completed=0))
                tasks=sorted(work,key=lambda x:x["at_ms"])
                trace=[]
                for job in tasks:
                    a=job["at_ms"]/1000+.002
                    trace.append(dict(start=a,target=a+(job["budget_ms"]-1)/1000,
                                      wire=live.wire(job),queued=a+.001))
                p["queue_trace"]=trace
                zero=trace[0]["queued"]
                left=list(zip(tasks,trace))
                t0=zero
                owed=False
                while left:
                    j=live.choose(policy,[e["target"] for _,e in left if e["queued"]<=t0],t0,owed)
                    owed=policy=="defer" and j!=0
                    job,e=left.pop(j)
                    e.update(selected=t0,grant=t0,released=t0+3.25)
                    r=p["rows"][job["id"]]
                    delay=(t0-e["start"])*1000
                    r.update(target_ms=job["budget_ms"]-1,server_queue_ms=delay,first_ms=delay+80,
                             e2e_ms=delay+3250)
                    for event in r["progress"]:
                        event[0]+=delay+5
                    t0=e["released"]
                due=sum(r["e2e_ms"]<=r["budget_ms"] for r in p["rows"])
                p.update(late=8-due,credited=due,on_time=due)
            data.append(item)
    return data+[dict(verified_end=True)]


class Offline(unittest.TestCase):
    def test_recount_the_published_simulation(self):
        outputs=b.study()
        path=Path(__file__).resolve().parents[1]/"evidence/queue-replay.json"
        self.assertEqual(outputs,json.loads(path.read_bytes()))
        totals={key:value["summary"] for key,value in outputs["scenarios"].items()}
        self.assertEqual([totals[p][k]["timely"] for p in ("cold-1","warm-1")
                          for k in ("fifo","deadline","defer","oracle")],[20,30,24,36,27,28,28,36])
        for value in totals.values():
            self.assertEqual(value["defer"]["lost"],0)
        self.assertFalse(outputs["serving_gain"])

    def test_one_bypass_never_sacrifices_a_timely_request_at_fixed_work(self):
        order=list(range(5))
        for items in product((1,3),repeat=5):
            for targets in product((1,4,8),repeat=5):
                new=b.play("defer",order,targets,items)
                t=0
                done={}
                for i in new:
                    t+=items[i]
                    done[i]=t
                self.assertEqual(sorted(new),order)
                for i in order:
                    if sum(items[:i+1])<=targets[i]:
                        self.assertLessEqual(done[i],targets[i])
        self.assertEqual(b.play("defer",order,[10,1,1,9,9],[1]*5),[0,3,1,4,2])

    def test_full_arrival_binding_and_resource_veto(self):
        data=fixture()
        stats=live.grade(data)
        self.assertEqual(stats["planned"],288)
        for key in b.POLICIES:
            for label in live.s.PHASES:
                m=stats["metrics"][key][label]
                self.assertEqual((m["arrivals"],m["eligible"],m["correct"]),(48,6,48))
        self.assertFalse(live.compare([data,fixture(17)])["eligible_for_review"])
        with self.assertRaises(ValueError):
            live.compare([data,data])
        for change in (lambda x:x[3]["wire"].reverse(),lambda x:x[4].update(order="deadline"),
                       lambda x:x[4]["trial"]["phases"][0]["queue_trace"][3].update(target=.1),
                       lambda x:x[4]["trial"]["phases"][0]["rows"][0].update(server_queue_ms=300),
                       lambda x:x[4]["trial"]["phases"][0]["queue_trace"][4].update(wire="a"*64)):
            wrong=copy.deepcopy(data)
            change(wrong)
            with self.assertRaises(ValueError):
                live.grade(wrong)
        data[4]["trial"]["phases"][0]["counter_delta"]["cancelled"]=1
        data[4]["trial"]["phases"][1]["host_ms"].update(n=400,p99=2,max=25)
        no=live.grade(data)["metrics"]["fifo"]
        self.assertEqual([no[q]["eligible"] for q in live.s.PHASES],[5,5])

    def test_only_advances_after_a_real_bypass_can_earn_robust_credit(self):
        def run(candidate,skew):
            def row(i):
                return dict(id=i,correct=True,credit=int(candidate and i==2),budget_ms=12000,
                            dispatch_wait_ms=.4,e2e_ms=(11990 if candidate else 12010) if i==2 else 14000)
            return dict(eligible=True,queue=dict(issued=list(range(8)),overtakes=[]),
                        queue_trace=[dict(start=skew,queued=skew,target=skew+12)]*8,
                        rows=[row(j) for j in range(8)])
        a=run(False,.023)
        b1=run(True,.003)
        def compare():
            return live.attributable([a]*6,[b1]*6)
        self.assertEqual(compare()["robust_gains"],0)
        b1["queue"].update(issued=[0,2,1,3,4,5,6,7],overtakes=[1])
        self.assertFalse(compare()["passed"])
        b1["rows"][2]["e2e_ms"]=11800
        a["rows"][2]["e2e_ms"]=12200
        self.assertEqual(compare()["robust_gains"],6)
        self.assertTrue(compare()["passed"])
        b1["queue"]["overtakes"]=[5]
        self.assertFalse(compare()["passed"])
        b1["rows"][2]["credit"]=0
        a["rows"][2]["credit"]=1
        self.assertEqual(compare()["delta"],[-1]*6)

    def test_overtakes_refer_to_the_actual_grant(self):
        data=fixture()
        p=data[6]["trial"]["phases"][0]
        tasks=live.workload(data[3]["seed"])
        trace=live.queue_review(p,tasks,"defer")
        pending=trace["arrived"][:]
        bypasses=[]
        for i,j in enumerate(trace["issued"]):
            if j!=pending[0]:
                bypasses.append(i)
            pending.remove(j)
        self.assertTrue(bypasses)
        self.assertEqual(trace["overtakes"],bypasses)

    def test_backend_clock_starts_after_the_grant(self):
        for field in ("time_to_first_token_ms","predicted_ms"):
            data=fixture()
            p=data[4]["trial"]["phases"][0]
            r=max(p["rows"],key=lambda r:r["server_queue_ms"])
            r["timings"][field]=4005
            with self.assertRaisesRegex(ValueError,"worker time outside permit"):
                live.grade(data)


    def test_cutoff_and_partial_runs_leave_every_arrival(self):
        data=fixture()
        trial=data[4]["trial"]
        trial.update(failure="ValueError",memory=[],startup_s=None)
        for p in trial["phases"]:
            for row in p["rows"]:
                row.clear()
            label=p["phase"]
            p.clear()
            p.update(phase=label,eligible=False,credited=0,failed=8,arrivals=8,rows=[
                dict(id=j["id"],budget_ms=j["budget_ms"],correct=False,status="worker_error",abort_ms=2)
                for j in live.workload(data[3]["seed"])])
        bad=live.grade(data)
        for q in live.s.PHASES:
            self.assertEqual(bad["metrics"]["fifo"][q]["arrivals"],48)
            self.assertEqual(bad["metrics"]["fifo"][q]["missing"],8)
            self.assertFalse(bad["effects"]["fifo_to_defer"][q]["passed"])


class Queue(unittest.IsolatedAsyncioTestCase):
    async def test_new_arrivals_do_not_starve_an_expired_head(self):
        gate=live.TrialGate("defer")
        result=[]
        now=time.monotonic()
        async def job(i,due):
            live.STAMP.set((str(i),now))
            await gate.acquire(now+due)
            result.append(i)
        await job(0,1)
        pending=[asyncio.create_task(job(i,d)) for i,d in [(1,-1),(2,60),(3,61)]]
        await asyncio.sleep(0)
        gate.release()
        await asyncio.sleep(0)
        pending.append(asyncio.create_task(job(4,30)))
        await asyncio.sleep(0)
        for _ in range(4):
            gate.release()
            await asyncio.sleep(0)
        await asyncio.gather(*pending)
        self.assertEqual(result,[0,2,1,3,4])
        self.assertEqual((gate.free,gate.current,len(gate.waiting)),(1,None,0))

    async def test_close_before_and_after_handoff_returns_the_permit(self):
        for policy in b.POLICIES:
            for after in (False,True):
                gate=live.TrialGate(policy)
                now=time.monotonic()
                async def job(i):
                    live.STAMP.set((str(i),now))
                    await gate.acquire(now+25)
                await job(0)
                one=asyncio.create_task(job(1))
                two=asyncio.create_task(job(2))
                await asyncio.sleep(0)
                if after:
                    gate.release()
                one.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await one
                if not after:
                    gate.release()
                await asyncio.wait_for(two,1)
                self.assertEqual(gate.current["wire"],"2")
                gate.release()
                self.assertFalse(gate.waiting)
                self.assertEqual(gate.free,1)
