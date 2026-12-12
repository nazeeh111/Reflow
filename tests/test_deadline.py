import asyncio
import unittest

from reflow.server import DeadlineGate


class PendingOrder(unittest.IsolatedAsyncioTestCase):
    async def test_urgent_work_cannot_interrupt_live_work(self):
        gate = DeadlineGate(1)
        await gate.acquire(40)
        a,b,c,d = [asyncio.create_task(gate.acquire(t)) for t in (100,10,10,5)]
        await asyncio.sleep(0)
        self.assertFalse(any(t.done() for t in (a,b,c,d)))
        d.cancel()
        await asyncio.gather(d, return_exceptions=True)
        gate.release()
        await b
        self.assertFalse(c.done())
        gate.release()
        await c
        self.assertFalse(a.done())
        gate.release()
        await a
        gate.release()
        self.assertEqual(gate.free, 1)
        self.assertFalse(gate.waiting)

    async def test_cancel_before_and_after_grant(self):
        for before in (True, False):
            gate = DeadlineGate(1)
            await gate.acquire(5)
            waiting = asyncio.create_task(gate.acquire(10))
            next_job = asyncio.create_task(gate.acquire(15))
            await asyncio.sleep(0)
            if before:
                waiting.cancel()
            gate.release()
            if not before:
                waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
            await asyncio.wait_for(next_job, 5)
            self.assertFalse(gate.waiting)
            self.assertEqual(gate.free, 0)
            gate.release()
            self.assertEqual(gate.free,1)
