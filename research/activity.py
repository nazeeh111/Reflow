"""Paired visible-client timer controls on a disposable Apple Silicon host."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from .foreground import run
from .host_delay import stage

# Reverse order within each load level. The original timer and Tk both stay visible.
STAGES=((0,False),(0,True),(2,False),(2,True),(2,True),(2,False),(0,True),(0,False))


@contextmanager
def bridge():
    if sys.platform!="darwin" or os.environ.get("REFLOW_RUNNER_TYPE")!="github-hosted":
        raise RuntimeError("requires a disposable macOS runner")
    with tempfile.TemporaryDirectory() as directory:
        file=Path(directory)/"activity.dylib"
        subprocess.run(["/usr/bin/clang","-dynamiclib","-fobjc-arc","-framework","Foundation",
                        str(Path(__file__).with_suffix(".m")),"-o",str(file)],check=True)
        lib=ctypes.CDLL(str(file))
        lib.activity_end.restype=None
        yield lib


def measure(timer):
    with bridge() as lib:
        for n,active in STAGES:
            if active and not lib.activity_start():
                raise RuntimeError("missing activity")
            try:
                with timer:
                    row=stage(n,True)
                row.update(tk_ms=timer.delay,activity=active,client_qos=lib.current_qos(),
                           background_policy=lib.background_policy())
                print("DELAY",json.dumps(row,allow_nan=False),flush=True)
            finally:
                if active:
                    lib.activity_end()


if __name__=="__main__":
    if sys.platform!="darwin" or os.environ.get("REFLOW_RUNNER_TYPE")!="github-hosted":
        raise SystemExit("disposable macOS hosts only")
    print("DELAY",json.dumps(dict(revision=os.environ["GITHUB_SHA"],cores=os.cpu_count(),
          arch=platform.machine(),os=platform.mac_ver()[0],gpu=False,desktop=True,
          test="client-activity")),flush=True)
    run(measure)
