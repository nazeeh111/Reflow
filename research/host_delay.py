"""Diagnose timer delay on an otherwise disposable host. No inference or task credit."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import os
import platform
import select
import subprocess
import sys
import threading
import time

from .measure import Pulse,distribution

INTERVAL=.05
STAGES=((0,False),(0,True),(1,True),(2,True),(2,False),(0,False))


def timed_wait(method,stop,readings):
    while not stop.is_set():
        due=time.perf_counter()+INTERVAL
        method(INTERVAL)
        if not stop.is_set() or time.perf_counter()>due:
            readings.append(max(0,(time.perf_counter()-due)*1000))


def sample(seconds,measure):
    from psutil import Process
    root=Process()
    data={"sleep":[],"select":[]}
    stop=threading.Event()
    waiters=[threading.Thread(target=timed_wait,args=(fn,stop,data[key])) for key,fn in (
         ("sleep",time.sleep),("select",lambda t:select.select([],[],[],t)))]
    for t in waiters:
        t.start()
    begin=time.monotonic()
    poll=[]
    try:
        with Pulse() as pulse:
            while time.monotonic()-begin<seconds:
                if measure:
                    start=time.monotonic()
                    sum(child.memory_info().rss for child in root.children(recursive=True))
                    poll.append((time.monotonic()-start)*1000)
                stop.wait(.1)
    finally:
        stop.set()
        for t in waiters:
            t.join()
    return dict(elapsed_s=time.monotonic()-begin,event_ms=distribution(pulse.delay),
                sleep_ms=distribution(data["sleep"]),select_ms=distribution(data["select"]),
                sample_work_ms=distribution(poll))


def stage(n,monitor):
    # Match the two-worker CPU budget with a bounded, deterministic arithmetic loop.
    program=("import math,time\nend=time.monotonic()+50\n"
             "while time.monotonic()<end:\n math.fsum(range(100000))")
    with ExitStack() as stack:
        children=[stack.enter_context(subprocess.Popen([sys.executable,"-c",program])) for _ in range(n)]
        try:
            result=sample(25,monitor)
            if any(p.poll() is not None for p in children):
                raise RuntimeError("short load control")
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
    return dict(busy=n,monitor=monitor,**result)


def compare(timer=None):
    for n,monitor in STAGES:
        if timer:
            with timer:
                row=stage(n,monitor)
            row["tk_ms"]=timer.delay
        else:
            row=stage(n,monitor)
        print("DELAY",json.dumps(row,allow_nan=False),flush=True)


if __name__=="__main__":
    if not (sys.platform=="darwin" and os.environ.get("REFLOW_RUNNER_TYPE")=="github-hosted"):
        raise SystemExit("load controls require a disposable macOS runner")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop",action="store_true")
    args=parser.parse_args()
    print("DELAY",json.dumps(dict(revision=os.environ["GITHUB_SHA"],cores=os.cpu_count(),
          arch=platform.machine(),os=platform.mac_ver()[0],gpu=False,desktop=args.desktop)),flush=True)
    if args.desktop:
        from .foreground import run
        run(compare)
    else:
        compare()
