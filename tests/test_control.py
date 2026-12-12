import unittest
from dataclasses import replace
from research.control import (Allocation, Device, Profile, Request, Signature, choose, fallback,
                              measured_release, recheck)


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.sig = Signature("hash", "tok", "CUDA", "device", "f16", "dense", (1, 2), (2048,), 3)
        self.owners = (Allocation("slab", frozenset(["prefix", "active"]), 500, True, True, 0, True),
                       Allocation("pool", frozenset(["g1", "g2"]), 400, True, True, 0, True))
        self.d = Device(self.sig, 100, 20, self.owners, frozenset(["active"]))
        self.q = [Request("waiting", 30, "prefix"), Request("active", 10, "prefix")]
        self.eager = Profile("plain", "eager", self.sig, 1, 256, 8, 45, 15, verified=True,
                             host_p99_ms=1)
        self.capture = replace(self.eager, mode="capture", name="new", graph="g3", capture_ms=5,
                               capture_peak=55, graph_retained=10, service_ms=2, warm_hits=5, eager_ms=8)

    def test_account_for_physical_sharing(self):
        self.assertEqual(self.d.retirement({"prefix", "g1"}), ())
        self.assertEqual(self.d.retirement({"prefix", "active", "g1", "g2"}), ("pool",))
        self.assertFalse(replace(self.owners[1], in_flight=1).reclaimable({"g1", "g2"}, set()))
        self.assertFalse(replace(self.owners[1], releasable=False).reclaimable({"g1", "g2"}, set()))
        self.assertFalse(replace(self.owners[1], exclusive=False).reclaimable({"g1", "g2"}, set()))
        with self.assertRaises(ValueError):
            replace(self.d, allocations=self.owners * 2)
        self.assertIsNone(choose(self.d, self.q, [replace(self.eager, scratch_peak=66)], "joint", 5))
        after = replace(self.d, observation=1, free=109)
        self.assertEqual(measured_release(self.d, after), 9)
        with self.assertRaises(ValueError):
            measured_release(after, self.d)

    def test_capture_cost_live_and_payback(self):
        self.assertIsNone(choose(self.d, self.q, [self.capture], "joint", 5))
        idle = replace(self.d, live=frozenset())
        decision = choose(idle, self.q, [self.capture], "joint", 5)
        self.assertEqual(decision.elapsed_ms, 7)
        self.assertFalse(recheck(decision, self.d))
        self.assertFalse(recheck(decision, replace(idle, observation=1)))
        for bad in (replace(self.capture, warm_hits=0), replace(self.capture, capture_peak=66),
                    replace(self.capture, graph_retained=45), replace(self.capture, host_p99_ms=6),
                    replace(self.capture, verified=False), replace(self.capture, capture_ms=11)):
            self.assertIsNone(choose(idle, self.q, [bad], "joint", 5))
        with self.assertRaises(ValueError):
            replace(self.capture, capture_ms=float("nan"))

    def test_joint_with_simple_winner_and_fallback(self):
        chunk = replace(self.eager, name="small", service_ms=3, prefill=64)
        batch = replace(self.eager, name="batch", batch=2, service_ms=9)
        reuse = replace(batch, name="reuse", prefix="prefix", service_ms=8)
        graph = replace(self.eager, name="fixed", mode="replay", graph="g1", service_ms=5)
        profiles = [self.eager, chunk, batch, reuse, graph]
        expected = {"eager": "plain", "chunked": "small", "fixed": "fixed",
                    "batch": "batch", "reuse": "reuse", "joint": "small"}
        for kind, name in expected.items():
            selection = choose(self.d, self.q, profiles, kind, 5)
            self.assertEqual(selection.profile.name, name)
            self.assertEqual(selection.requests[0], "active")
        optimized = replace(graph, batch=2, prefix="prefix", name="combined", service_ms=2)
        combined = profiles + [optimized]
        self.assertEqual(choose(self.d, self.q, combined, "joint", 5).profile, optimized)
        self.assertEqual(choose(self.d, self.q, fallback(combined, self.sig), "joint", 5).profile, chunk)
        for sig in (replace(self.sig, addresses=(4096,)), replace(self.sig, allocation_epoch=4),
                    replace(self.sig, dtype="f32"), replace(self.sig, kv_layout="other")):
            self.assertIsNone(choose(replace(self.d, signature=sig), self.q, combined, "joint", 5))

    def test_shared_state_must_remain_observed_until_dispatch(self):
        plan = choose(self.d, self.q, [self.eager], "joint", 5)
        self.assertTrue(recheck(plan, self.d))
        for changed in (replace(self.d, allocations=()), replace(self.d, live=frozenset()),
                        replace(self.d, free=120), replace(self.d, reserve=19)):
            self.assertFalse(recheck(plan, changed))
        for name in ("prefix", "g1"):
            p = (replace(self.eager, prefix=name) if name == "prefix" else
                 replace(self.eager, mode="replay", graph=name))
            for a in (Allocation("other", frozenset([name]), 10, completion_observed=False),
                      Allocation("other", frozenset([name]), 10, in_flight=1, completion_observed=True)):
                state = replace(self.d, allocations=(*self.owners, a))
                self.assertIsNone(choose(state, self.q, [p], "joint", 5))

    def test_infeasible_head_does_not_hide_later_deadlines(self):
        jobs = [Request("soon", 1), Request("possible", 15)]
        plan = choose(self.d, jobs, [self.eager], "eager", 5)
        self.assertEqual(plan.requests, ("possible",))
        self.assertEqual(plan.predicted_on_time, 1)
        batch = replace(self.eager, batch=2)
        self.assertFalse(fallback([batch], self.sig)[0].verified)

    def test_expired_or_busy_does_not_enter_replay(self):
        graph = replace(self.eager, mode="replay", graph="g1")
        self.assertIsNone(choose(self.d, [Request("expired", -1)], [graph], "joint", 5))
        d = replace(self.d, allocations=(replace(self.owners[1], in_flight=1),))
        self.assertIsNone(choose(d, self.q, [graph], "joint", 5))

    def test_unknown_physical_values_never_authorize_work(self):
        for invalid in (float("nan"), float("inf"), -1, 1.5, True):
            for spec, field in ((self.d,"free"),(self.d,"reserve"),(self.d,"observation"),
                                (self.owners[0],"reserved"),(self.owners[0],"in_flight"),
                                (self.eager,"scratch_peak"),(self.eager,"kv_growth"),
                                (self.sig,"allocation_epoch")):
                with self.subTest(field=field,invalid=invalid), self.assertRaises(ValueError):
                    replace(spec,**{field:invalid})
        for field in ("exclusive","releasable","completion_observed"):
            with self.assertRaises(ValueError):
                replace(self.owners[1], **{field:"false"})
        with self.assertRaises(ValueError):
            replace(self.eager,verified="false")

    def test_snapshot_alias_cannot_authorize_graph_over_live_storage(self):
        graph = replace(self.eager,mode="replay",graph="g1")
        live = {"g2"}
        pool = replace(self.owners[1], owners={"g1","g2"})
        buffers = [pool]
        state = replace(self.d, live=live, allocations=buffers)
        live.clear()
        buffers.clear()
        self.assertEqual(state.live,frozenset(["g2"]))
        self.assertEqual(state.retirement({"g1","g2"}),())
        self.assertIsNone(choose(state, self.q, [graph], "fixed", 5))
        self.assertEqual(choose(state, self.q, [graph,self.eager], "joint", 5).profile,self.eager)
        released = replace(state, live=frozenset(), observation=state.observation+1)
        self.assertEqual(choose(released,self.q,[graph],"fixed",5).profile,graph)
