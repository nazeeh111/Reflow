"""Exercise replay accounting separately from actual packaged-model jobs."""
import threading
import unittest
from unittest.mock import patch

from research.conformance import replay
from research.protocols import PATHS
from tests.test_gateway import stream_fixture


def digits(value):
    if isinstance(value,list):
        return list(map(digits,value))
    if isinstance(value,dict):
        return {k:digits(v) for k,v in value.items()}
    if type(value) is str:
        return {'{"n":':'6','7}':'','{"n":7}':'6'}.get(value,value)
    return value


class Mixed(unittest.TestCase):
    def exercise(self, acknowledge=True, change=False):
        barrier = threading.Barrier(3,timeout=30)
        state = dict(model="demo",worker_sha256="x",sha256="y",session="z",device="cpu",
                     workload=dict(concurrency=1),counters=dict(cancelled=0,active=0,queued=0))
        posted = []
        def status(*args):
            if change and state["counters"]["cancelled"]==3:
                return dict(state,session="changed")
            return state

        def post(port,key,path,body,timeout,observation):
            proto = next(k for k,v in PATHS.items() if v==path)
            tool = "tools" in body
            values = stream_fixture(proto,tool)
            observation.update(http_status=200,queue_ms=5)
            if not tool and "single digit" in str(body):
                values=digits(values)
            if len(posted)<9:
                posted.append((proto,"tools" if tool else "text" if "single digit" in str(body) else "schema"))
                barrier.wait()
            try:
                yield from values
            finally:
                if acknowledge and "Count from one" in str(body):
                    state["counters"]["cancelled"]+=1
        with patch("research.conformance.status_at",side_effect=status), \
             patch("research.conformance.post",side_effect=post):
            report = replay(123,"test","demo",True)
        self.assertEqual(len(report["results"]),12)
        for i in (0,3,6):
            self.assertEqual({a for a,_ in posted[i:i+3]},set(PATHS))
            self.assertEqual({b for _,b in posted[i:i+3]},{"schema","text","tools"})
        return report

    def test_mixed_then_checked_cancel(self):
        result = self.exercise()
        self.assertTrue(result["passed"], result["results"])
        for r in result["results"][-3:]:
            self.assertEqual(len(r["requests"]),3)
            self.assertEqual(r["observed_cancellations"],1)

    def test_unobserved_close_and_worker_change_are_not_passes(self):
        self.assertFalse(self.exercise(False)["passed"])
        self.assertFalse(self.exercise(change=True)["passed"])

    def test_only_exact_integer_calls_in_order(self):
        from research.conformance import check
        for calls,reason in (([4],"second lookup missing"),([7,4],"wrong tool order"),
                             ([4,7.0],"not an integer"),([4,4],"wrong tool order")):
            result = dict(text="",calls=[dict(name="lookup",arguments={"n":n}) for n in calls])
            with patch("research.conformance.decode",return_value=result), self.assertRaisesRegex(ValueError,reason):
                check(lambda body: [],"responses","test","tools")
