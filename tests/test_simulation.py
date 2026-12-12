import unittest
from collections import Counter
from dataclasses import replace
from itertools import product
from random import Random

from research.sim_check import checks
from research.simulation import (Job, Cost, Policy, Cache, Memory, MIB, SLAB, PAGE,
                                 phase, RESERVE, SHARED, PRIVATE)


def replay(jobs, policy=None, cost=None, prime=(), demand=None):
    p=policy or Policy(8,1024,448,True,"off")
    c=cost or Cost()
    return phase(p,c,jobs,Memory(p,c),Cache(p.pages,p.prefix),demand or Counter(),prime)


class Simulation(unittest.TestCase):
    def test_external_control_and_real_queue_residuals(self):
        r=checks()
        self.assertIsNone(r["gpu_measurements"])
        for c in r["closed_batch"]:
            self.assertLess(abs(c["relative_error"]),.061)
        a,b = r["cpu_reconstruction"]
        self.assertEqual((a["arrivals"],a["observed"],a["changed_credit"]),(384,71,15))
        self.assertEqual((b["changed_credit"],b["reconstructed"]),(0,71))

    def test_serial_matches_closed_form_lindley_recursion(self):
        rng=Random(7021)
        for trial in range(15):
            now=0
            work=[]
            for i in range(12):
                now+=rng.randrange(120000)
                work.append(Job(i,now,"control",128,32,rng.randint(1,32),1000000))
            result=replay(work,Policy(1,256,256,False,"off"),Cost(outstanding=12))
            finish=0
            for job,row in zip(work,result["rows"]):
                begin=max(job.at,finish)
                finish=begin+11000+(job.output-1)*9400
                self.assertEqual(row,["complete",begin-job.at,begin+11000-job.at,
                                      finish-job.at,0,job.output])

    def test_uniform_batch_closed_form_and_budget(self):
        for prefix,mode,limit in product((False,True),("off","fixed"),(1,8,17)):
            work=[Job(i,0,"digest",128,limit,limit,1000,str(i),128) for i in range(8)]
            result=replay(work,Policy(8,1024,448,prefix,mode),prime=[j.cache_key for j in work])
            capture=4*32000 if mode=="fixed" else 0
            finish=capture+(11000 if prefix else 29400)+(limit-1)*(6700 if mode=="fixed" else 9400)
            self.assertEqual(result["elapsed"],finish)
            self.assertEqual(result["capture_us"],capture)
            for r in result["rows"]:
                self.assertEqual((r[1],r[3],r[4]),(capture,finish,112 if prefix else 0))

    def test_private_reservations_do_not_evict_a_pinned_prefix(self):
        cache=Cache(6,True)
        cache.lru[("A",2)]=0
        cache.lru[("B",2)]=0
        one=Job(0,0,"x",33,1,1,1,"A",32)
        r=cache.acquire(one,0,[])
        self.assertEqual(r.hit,32)
        other=replace(one,idx=1,prefix="C")
        t=cache.acquire(other,0,[r])
        self.assertEqual((cache.evicted,cache.used([r,t])),(2,6))
        self.assertIn(("A",2),cache.lru)
        self.assertIsNone(cache.acquire(other,0,[r,t]))
        cache.finish(t,True)
        self.assertNotIn(("C",2),cache.lru)
        cache.finish(r,True)
        cache.check([])

    def test_no_cancellation_contaminates_a_replay(self):
        for at in (100,20000,50000):
            tasks=[Job(0,0,"code",512,48,48,1000000,"X",384,cancel=at),
                   Job(1,0,"text",50,4,4,500000),Job(2,100000,"code",513,1,1,500000,"X",384)]
            rows=replay(tasks,Policy(4,256,256,True,"off"))["rows"]
            self.assertEqual(rows[0][0],"cancelled")
            self.assertGreaterEqual(rows[0][3],at)
            self.assertEqual((rows[1][0],rows[1][-1],rows[2][4]),("complete",4,0))

    def test_logical_eviction_does_not_buy_capture(self):
        job=Job(0,0,"a",128,20,20,1000000)
        p=Policy(8,1024,448,True,"adaptive")
        cost=Cost(room=1000*MIB)
        demand=Counter({1:30})
        yes=replay([job],p,cost,demand=demand)
        no=replay([job],p,replace(cost,returns_memory=False),demand=demand)
        self.assertEqual((yes["returned"],yes["replay"],yes["release_us"]),(SLAB*PAGE,19,4000))
        self.assertEqual((no["returned"],no["replay"],no["eager"],no["release_us"]),(0,0,19,4000))
        self.assertGreater(no["skipped"],0)
        self.assertEqual(yes["committed"],256*PAGE+SHARED+PRIVATE)
        self.assertFalse(replay([job],p,cost,demand=Counter({1:13}))["capture_us"])
        for v in [yes,no]:
            self.assertLessEqual(v["peak"]+RESERVE,cost.room)

    def test_capture_never_stalls_live_requests_or_reuses_a_moved_graph(self):
        p=Policy(8,1024,448,True,"adaptive")
        c=Cost()
        mem,cache=Memory(p,c), Cache(448,True)
        j=Job(0,0,"code",128,40,40,1_000_000)
        d=Counter({1:40})
        self.assertEqual(mem.prepare(d,[cache.acquire(j,0,[])],cache),[])
        self.assertEqual(mem.prepare(d,[],cache),[32000])
        mem.epoch+=1
        r=phase(p,c,[j],mem,cache,d)
        self.assertEqual((r["eager"],r["replay"]),(39,0))
        slow=replace(c,capture=50_001)
        self.assertEqual(replay([j],p,slow,demand=d)["capture_us"],0)

    def test_saturation_and_queued_cancel(self):
        job=Job(0,0,"long",128,20,20,1000)
        jobs=[job,replace(job,idx=1,cancel=1),replace(job,idx=2),replace(job,idx=3,at=2)]
        rows=replay(jobs,Policy(1,256,256,False,"off"),Cost(outstanding=2))["rows"]
        self.assertEqual([x[0] for x in rows],["complete","cancelled","rejected","complete"])
        self.assertEqual(rows[1][3],1)
        self.assertGreater(rows[3][1],0)

    def test_closed_form_across_fixed_widths_without_extra_queue_space(self):
        for slots in (1,2,4,8):
            # Every decode has the same length so the exact FIFO service
            # formula is a block of identical jobs for each group of slots.
            policy=Policy(slots,1024,448,False,"off")
            jobs=[Job(i,0,"a",128,8,8,900000) for i in range(24)]
            r=replay(jobs,policy)
            per_batch=11000+(128*slots-128)*18400//896+7*9400
            for i,row in enumerate(r["rows"]):
                if i>=16:
                    self.assertEqual(row,["rejected",0,None,0,0,0])
                else:
                    self.assertEqual((row[1],row[3]),(i//slots*per_batch,(i//slots+1)*per_batch))

    def test_arrival_at_fence_and_complete_block_only(self):
        p=Policy(1,256,256,True,"off")
        a=Job(0,0,"a",128,1,1,11000,"key",128)
        b=replace(a,idx=1,at=10999)
        c=replace(a,idx=2,at=11000)
        rows=replay([a,b,c],p,Cost(outstanding=1))["rows"]
        self.assertEqual(rows[0][3],11000)
        self.assertEqual(rows[1][0],"rejected")
        self.assertEqual(rows[2][4],112)
        self.assertEqual(rows[2][1],0)
        self.assertEqual(replace(a,prompt=16,shared=16).cache_key,None)

    def test_no_future_length_or_quality_oracle_at_admission(self):
        job=Job(0,0,"a",3000,1000,1,1000000)
        p=Policy(8,1024,256,True,"off")
        second=replace(job,idx=1,prompt=90,limit=64)
        before=replay([job,second],p)["rows"]
        after=replay([replace(job,valid=False),replace(second,output=3)],p)["rows"]
        self.assertEqual(before[1][1],before[0][3])
        self.assertEqual(before[1][1],after[1][1])
        self.assertEqual(before[0],after[0])

    def test_false_credit_and_changed_work_cannot_pass_verification(self):
        from copy import deepcopy
        from research.sim_study import grade, draws
        from research.sim_summary import compare
        c=Cost()
        j=draws(9391)
        r=replay(j)
        g=grade(r,j,c)
        self.assertEqual(g["offered"],31)
        self.assertEqual(g["cancel_checks"],1)
        self.assertEqual(g["offered"],g["rejected"]+g["valid"]+g["invalid"])
        self.assertEqual(g["credit"],sum(x[0]=="complete" and t.valid and x[3]<=t.budget
                                           for t,x in zip(j,r["rows"])))
        for op in ("remove","early","latency","memory","sample"):
            bad=deepcopy(r)
            if op=="remove": bad["rows"].pop()
            if op=="early": bad["rows"][0][3]=1
            if op=="latency": bad["rows"][1][1]=-1
            if op=="memory": bad["peak"]=c.room
            if op=="sample": bad["poll_max"]=c.host_limit+1
            with self.assertRaises(ValueError): grade(bad,j,c)
        with self.assertRaises(ValueError):
            compare([(j,r,c)],[(draws(9392),r,c)])

    def test_control_grid_uses_common_limits_and_cold_inputs(self):
        from research.sim_study import grid, draws, FAMILIES, both, grade
        items=list(grid())
        self.assertEqual(len({p.key for f,p in items}),41)
        self.assertEqual({f for f,p in items},set(FAMILIES))
        jobs=draws(714830)
        inverted=draws(714830,True)
        self.assertEqual([r.at for r in jobs],[r.at for r in inverted])
        self.assertEqual([replace(r,idx=i) for i,r in enumerate(inverted[j^7] for j in range(32))],jobs)
        for cost,family in product((Cost(),Cost("tight",room=1000*MIB)),FAMILIES):
            p=next(p for f,p in items if f==family)
            cold,warm=both(p,cost,jobs,draws(509112))
            for item,work in zip((cold,warm),(jobs,draws(509112))):
                self.assertEqual(grade(item,work,cost)["offered"],31)
            self.assertEqual(cold["prime_us"],0)
            self.assertGreater(warm["prime_us"],0)

    def test_prime_poll_and_crossover_are_mandatory(self):
        from research.sim_study import both, draws
        job=Job(0,0,"a",128,1,1,1000000)
        with self.assertRaisesRegex(ValueError,"priming poll"):
            replay([job],cost=Cost(host_limit=11000),prime=[("A",16)])
        p=Policy(8,1024,448,True,"adaptive")
        with self.assertRaisesRegex(ValueError,"preceding workload"):
            both(p,Cost(),draws(9121),draws(9121))
        a,b=draws(10),draws(11)
        cold,warm=both(p,Cost(),a,b)
        _,other=both(p,Cost(),a,draws(19))
        self.assertEqual(warm["capture_us"],other["capture_us"])
        self.assertGreaterEqual(warm["poll_max"],Cost.prefill(256))

    def test_numerical_gate_at_capture_and_dispatch(self):
        p=Policy(8,1024,448,True,"fixed")
        j=Job(0,0,"text",128,3,3,32000)
        control=replay([j],replace(p,graphs="off"))
        refused=replay([j],p,Cost(certified=False))
        self.assertEqual(refused["rows"],control["rows"])
        self.assertEqual((refused["capture_us"],refused["replay"]),(0,0))
        bad=replay([j],p,Cost(mismatch=True))
        self.assertEqual((bad["discarded"],bad["fallback"],bad["eager"],bad["replay"]),(1,2,2,0))
        self.assertEqual((bad["rows"][0][-1],bad["rows"][0][3]),(3,control["elapsed"]+128000+6700))
        self.assertGreater(bad["rows"][0][3],j.budget)
        self.assertGreater(bad["committed"],refused["committed"])

    def test_queued_and_executing_cancellations_remain_separate(self):
        j=Job(0,0,"code",128,128,64,900000,cancel=65000)
        fixed=Policy(8,1024,448,False,"fixed")
        self.assertEqual(replay([j],fixed)["interrupts"],[[0,"queued",0]])
        self.assertEqual(replay([replace(j,cancel=5)])["interrupts"][0][1],"prefill")
        self.assertEqual(replay([j])["interrupts"][0][1],"decode")

    def test_matched_release_ablations_survive_selection(self):
        from research.sim_study import PROBES, SCENARIOS, arms, both, draws
        for c in SCENARIOS:
            self.assertEqual(set(PROBES).issubset(arms(c)), c.name in ("tight","pinned"))
        for c in SCENARIOS[1:3]:
            for key,p in PROBES.items():
                cold,warm=both(p,c,draws(714830),draws(509112))
                self.assertEqual(cold["release_us"],0)
                self.assertEqual(warm["release_us"],4000 if key=="large_adaptive" else 0)
                actual=SLAB*PAGE if key=="large_adaptive" and c.returns_memory else 0
                self.assertEqual(warm["returned"],actual)
