"""Exercise abstract TLC boundaries with the actual policy guard functions."""
from dataclasses import replace
import json
from pathlib import Path
import unittest

from research.control import (Allocation, Device, Profile, Request, Signature, choose, recheck,
                              measured_release, fallback)
from research.measure import file_hash
from tools.check_ownership import ROOT, FAULTS, JAR


class ModelAgreement(unittest.TestCase):
    def test_model_run_pins_every_mutant(self):
        r = json.loads((ROOT.parents[1]/"evidence/simulation/ownership.json").read_bytes())
        self.assertEqual(r["checker"],JAR)
        self.assertEqual(r["model"],file_hash(ROOT/"Ownership.tla"))
        self.assertEqual(r["config"],file_hash(ROOT/"Ownership.cfg"))
        self.assertEqual({k:x["rule"] for k,x in r["witnesses"].items()},FAULTS)
        # Each user can be live, idle with a reference, or forgotten.
        # Two launch states and two budgets, then two return and two
        # idle states. One tight fallback. Roomy testing, four checked
        # states and four terminal choices retain verdict and epoch.
        self.assertEqual(r["states"],3**2 * 2 * 2 + 2 + 2 + 1 + 1 + 4 + 4)
        self.assertEqual({k:len(x["actions"]) for k,x in r["witnesses"].items()},
                         dict(live=1,alias=5,fence=5,logical=6,peak=8,numeric=10,epoch=11))

    def test_all_interleavings_before_return(self):
        sig=Signature("model","tokenizer","sim","device","bf16","dense",(1,),(512,),0)
        for a in (0,1,2):
            for b in (0,1,2):
                live=frozenset(str(i) for i,v in enumerate((a,b)) if v==2)
                owners=frozenset(str(i) for i,v in enumerate((a,b)) if v)
                for flying in (0,1):
                    slab=Allocation("group",frozenset({"0","1"}),4,True,True,flying,not flying)
                    for spare in (3,4):
                        state=Device(sig,spare,2,(slab,),live)
                        discarded=slab.owners-owners
                        allowed=state.retirement(discarded)
                        self.assertEqual(allowed,() if flying or owners else ("group",))
                        # A request to forget a live owner cannot make it free.
                        if live:
                            self.assertFalse(state.retirement(slab.owners))
                        if not allowed:
                            continue
                        pending=replace(state,observation=1)
                        self.assertEqual(measured_release(state,pending),0)
                        idle=replace(pending,observation=2,free=spare+4,allocations=())
                        self.assertEqual(measured_release(pending,idle),4)
                        q=[Request("arriving",100)]
                        p=Profile("capture","capture",sig,1,256,2,1,1,capture_ms=1,capture_peak=5,
                                  graph_retained=2,graph="bucket",warm_hits=10,eager_ms=5,verified=True)
                        self.assertEqual(p.extra_bytes(),6)
                        self.assertIsNone(choose(pending,q,[p],"joint",50))
                        proposal=choose(idle,q,[p],"joint",50)
                        self.assertEqual(proposal is not None,spare==4)
                        if proposal:
                            self.assertTrue(recheck(proposal,idle))
                            moved=replace(idle,signature=replace(sig,allocation_epoch=1))
                            self.assertFalse(recheck(proposal,moved))
                            quarantined=fallback([p],sig)
                            self.assertIsNone(choose(idle,q,quarantined,"joint",50))
