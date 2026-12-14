"""Distinguish preallocated device capacity, process accounting and live references."""
from collections import Counter
import json
from pathlib import Path
import unittest

from research import pool_replay as p
from tools import check_pools as checked


class PoolControl(unittest.TestCase):
    def test_peak_includes_intermediate_grants(self):
        seed=4303667444272458674
        raw=p.SOURCE.read_bytes().splitlines()
        n=next(i for i,row in enumerate(raw) if json.loads(row).get("seed")==seed)
        other=json.loads(raw[n])["warm_seed"]
        policy=p.study.PROBES["large_off"]
        cost=next(c for c in p.study.SCENARIOS if c.name=="tight")
        mem=p.sim.Memory(policy,cost)
        cold=p.sim.phase(policy,cost,p.study.draws(seed),mem,p.sim.Cache(mem.pages,True),Counter())
        cache=p.Record(mem.pages)
        warm=p.sim.phase(policy,cost,p.study.draws(other),mem,cache,Counter(cold["histogram"]),p.study.PRIME)
        counts=p.audit(cache.ops)
        self.assertEqual(warm["kv_peak_pages"],447)
        self.assertEqual((counts["peak"],counts["fenced"],counts["evicted_pages"]),(448,447,112))
        self.assertEqual(warm["committed"],448*p.sim.PAGE)
        self.assertEqual(warm["returned"],0)

    def test_no_release_or_eviction_of_another_owner(self):
        key=("same",16)
        start=[("open",256,(key,)),("reserve",1,19,key,16,()),("reserve",2,18,key,16,())]
        end=[("release",1,True),("fence",18),("release",2,False)]
        result=p.audit(start+end)
        self.assertEqual((result["peak"],result["cancelled_live"],result["shared"]),(21,1,1))
        for bad in (("release",3,True),("reserve",1,1,None,0,()),("wait",5,1,None),
                    ("reserve",4,252,None,0,(key,)),("fence",20)):
            with self.assertRaises(ValueError,msg=bad):
                p.audit(start+[bad]+end)
        with self.assertRaises(ValueError):
            p.audit(start+end[:2])

    def test_cancellation_does_not_publish_a_prefix(self):
        key=("new",16)
        seq=[("open",256,()),("reserve",1,19,key,0,()),("release",1,True)]
        with self.assertRaises(ValueError):
            p.audit(seq+[("reserve",2,17,key,16,()),("release",2,False)])
        self.assertEqual(p.audit(seq+[("reserve",2,17,key,0,()),("release",2,False)])["peak"],19)

    def test_graph_price_and_retained_pool_survive_deletion(self):
        for k,mib in ((1,2),(2,4),(4,4),(8,6)):
            a,b,c,d=p.graph_history([k])
            expected=mib<<20
            self.assertEqual((a[-1],b[-2],b[-1],c[-1],d[-1]),(expected,0,expected,expected,expected))
        rows=p.graph_history([1,2,4,8])
        self.assertEqual(len(rows),16)
        self.assertEqual(rows[-1][1:4],(0,0,0))
        self.assertEqual(rows[-1][-1],max(x[-2] for x in rows))

    def test_original_boundaries_and_corrected_maxima(self):
        source=p.SOURCE.parent
        corrections=json.loads((source/"occupancy.json").read_bytes())
        control=json.loads((source/"allocator-plan.json").read_bytes())
        self.assertEqual(p.file_hash(p.SOURCE),p.LEDGER)
        self.assertEqual(corrections["source"],control["source"])
        self.assertEqual((len(corrections["groups"]),len(corrections["changes"])),(100,184))
        self.assertTrue(all(c["recorded"]==c["peak"] and c["phases"]==32 and c["arrivals"]==1024
                            for c in corrections["groups"].values()))
        self.assertTrue(all(0<c["peak"]-c["recorded"]<=8 and c["peak"]<=c["capacity"]
                            for c in corrections["changes"]))
        self.assertEqual(sum(c["offers"] for c in control["groups"].values()),16384)
        self.assertEqual(sum(c["reserve"] for c in control["groups"].values()),15690)
        self.assertEqual((control["graph_histories"],control["boundary_probes"],control["graph_actions"]),
                         (96,15,1124))
        self.assertFalse(control["gpu_measured"])
        self.assertIsNone(control["physical_bytes_reclaimed"])
        self.assertEqual(len(checked.MAG),2)
        self.assertEqual(len(checked.VLLM),2)
        self.assertEqual(len(checked.CASES),5)

    def test_reconstructed_cpu_receipt_matches_the_hosted_ledger(self):
        source=p.SOURCE.parent
        proof=json.loads((source/"allocator-receipt.json").read_bytes())
        data=(source/"allocator-check.json").read_bytes()
        body=json.loads(data)
        self.assertEqual(checked.sha256(data).hexdigest(),proof["sha256"])
        self.assertEqual(proof["sha256"],"92f60fba0e744d88f5bc0934fa25e992bafa775a886f7a2fcf9c86fef32d63ac")
        self.assertEqual((proof["run"],proof["job"]),(49404218708,152061937471))
        self.assertEqual((body["revision"],body["run"],body["binary"]),
                         (proof["revision"],proof["run"],proof["binary"]))
        expected=json.loads((source/"allocator-plan.json").read_bytes())
        self.assertEqual(body,checked.record(proof["revision"],proof["run"],proof["binary"],expected))
        totals=Counter()
        for group in expected["groups"].values():
            totals.update(group)
        self.assertEqual(totals["reserve"],totals["release"])
        self.assertEqual((totals["denied"],totals["wait"],totals["shared"],totals["hits"]),
                         (662,115217,4343,7619))
        self.assertEqual(totals["offers"]-totals["denied"]-totals["reserve"],32)
        self.assertEqual(totals["cancelled_live"],480)

    def test_unused_pages_must_be_taken_before_an_idle_prefix(self):
        from unittest.mock import Mock,patch
        pool=Mock()
        pages=[Mock(block_id=i) for i in range(1,5)]
        pages[0].ref_cnt=1
        pool.null_block.is_null=True
        pool.reset_prefix_cache.return_value=False
        pool.get_num_free_blocks.side_effect=[4,3,3,3,1]
        pool.get_new_blocks.side_effect=[pages,ValueError("too many"),[pages[1],pages[3]]]
        pool.is_block_writable.return_value=False
        with patch.object(checked,"publish"), self.assertRaisesRegex(ValueError,"before uncached"):
            checked.boundary(lambda *_:pool)
        self.assertEqual([call.args[0] for call in pool.get_new_blocks.call_args_list],[4,4,2])

    def test_priority_replay_matches_the_second_hosted_ledger(self):
        source=p.SOURCE.parent
        proof=json.loads((source/"priority-receipt.json").read_bytes())
        data=(source/"priority-check.json").read_bytes()
        self.assertEqual((proof["run"],proof["job"]),(49406595320,152070313824))
        self.assertEqual(proof["sha256"],"9b21e2851b297fc177c156c1365edfba2ae961122f0b93285bbeb38ab50dce2c")
        self.assertEqual(checked.sha256(data).hexdigest(),proof["sha256"])
        self.assertEqual(proof["archive"]["digest"],"sha256:5f982b5d682442e03d036761edff702ae6782dacf7a6f6cf8e84804a24fb1aff")
        plan=json.loads((source/"allocator-plan.json").read_bytes())
        body=json.loads(data)
        self.assertEqual(body,checked.record(proof["revision"],proof["run"],proof["binary"],plan,priority=True))
        first=json.loads((source/"allocator-check.json").read_bytes())
        self.assertEqual((body["sources"],body["replay"]),(first["sources"],first["replay"]))
        self.assertTrue(body["uncached_first"])
        self.assertFalse(body["measured_gpu"] or body["release_claim"])
