"""Reproduce unexpected first-call-only responses in a disposable installation.

The two extra passes run only in this diagnostic. They cannot qualify a release.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile

from reflow.client import status_at
from reflow.models import digest
from reflow.protocols import PATHS, payload, require
from tools.installed import install, exercise
from .tool_order import MODEL, WEIGHTS, exact, observe
from .tool_return import QUESTION

# Same immutable packages as the installation rehearsal, separate from a new release.
BUILD = 49231661688
FILES = {
    "darwin": ("macos.pkg","efe1101dfc385a496ad7913745994d2c2e27309ed2c1b797d35578d2b60d3033"),
    "linux": ("linux-amd64.deb","8e6da1e3860fd6fb3eb90aa4719cabd0998c2a865cae315bb69da76e2ddecd96"),
    "win32": ("windows.zip","4f5ec0ebd62b64b196fa7e19348874e6616fa30ecddfb7e14e1ac40f929d29a0"),
}
INSTRUCTIONS = {
    "order":"Emit all requested tool calls in the same response, in order. Use a separate call for each set of arguments.",
    "repeat":"You may call the same function multiple times. Make every requested call.",
}
VARIANTS = ("original","isolated",*INSTRUCTIONS)


def body(api, variant, when, prompt=QUESTION):
    require(variant in VARIANTS and api in PATHS and when in ("before","after"),"invalid diagnostic")
    request = payload(api, MODEL, prompt, "tools")
    if variant!="original":
        # No diagnostic condition may read a prefix from a different arm.
        request["cache_salt"] = f"diag-{when}-{variant}-{api}"
    if variant in INSTRUCTIONS:
        value=INSTRUCTIONS[variant]
        if api=="chat":
            request["messages"].insert(0,dict(role="system",content=value))
        else:
            request["instructions" if api=="responses" else "system"]=value
    return request


def inspect_calls(port,key,state,when):
    require(state["engine"]=="magnitude" and state["device"]=="cpu" and state["sha256"]==WEIGHTS
            and [state["workload"][k] for k in ("context","concurrency","prefill")]==[4096,1,256],
            "unexpected model or workload")
    def output(item):
        print("CALL_PROBE",json.dumps(item,sort_keys=True,separators=(",",":"),allow_nan=False),flush=True)
    output(dict(phase=when,worker=state["worker_sha256"],model=state["sha256"],system=sys.platform,
                startup_s=state["startup_seconds"],build=BUILD))
    for variant in VARIANTS:
        for api in PATHS:
            job=(api,"mandatory",[4,7],body(api,variant,when))
            row=observe(port,key,job)
            output(dict(phase=when,variant=variant,api=api,
                        ordered=row["status"]=="complete" and exact(row["calls"],[4,7]),**row))
    last=status_at(port,key)
    require(last["session"]==state["session"] and last["worker_sha256"]==state["worker_sha256"],
            "worker changed")


def main(observer=inspect_calls, *, files=FILES):
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("REFLOW_RUNNER_TYPE")=="github-hosted",
            "only on disposable hosted runners")
    name,sha=files[sys.platform]
    package=(Path("dist")/("Reflow-0.1.0-native-"+name)).resolve(strict=True)
    require(digest(package)==sha,"unexpected installer")
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        env={k:v for k,v in os.environ.items() if k.upper() in (
            "PATH","HOME","USERPROFILE","TMPDIR","TEMP","TMP","USER","LANG","LOCALAPPDATA",
            "APPDATA","PROGRAMDATA","PROGRAMFILES","PROGRAMFILES(X86)","SYSTEMROOT","WINDIR","COMSPEC",
            "PATHEXT","LC_ALL","SYSTEMDRIVE","LD_LIBRARY_PATH")}
        cmd,_=install(package,root,env)
        if sys.platform=="darwin":
            exercise(cmd,root,env,MODEL,portable=True)
        exercise(cmd,root,env,MODEL,inspect_calls=observer)


if __name__=="__main__":
    main()
