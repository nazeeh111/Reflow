"""Prepare public, digest-pinned weights for isolated integration jobs."""
import argparse
import json
import time
import urllib.request
from pathlib import Path

from reflow.cli import describe
from reflow.models import CATALOG, Library, Redirect, private_dir
from reflow.plan import Workload


def prepare(home, name, context, concurrency, prefill=256):
    lib = Library(home)
    spec = CATALOG[name]
    plan = describe(home, name, Workload(context, concurrency, prefill), "cpu", download=True)
    print(json.dumps(plan, sort_keys=True), flush=True)
    if plan["fit"] != "likely":
        raise ValueError("insufficient measured capacity for live test")
    # Real interrupted transfer. Leave at most 64 KiB to resume on the main path.
    part = lib.path(name).parent / (spec["sha256"] + ".part")
    opener = urllib.request.build_opener(Redirect())
    if not lib.path(name).exists() and not part.exists():
        request = urllib.request.Request(spec["url"], headers={"Range": "bytes=0-65535",
                                                               "Accept-Encoding": "identity"})
        with opener.open(request, timeout=90) as r:
            if r.status == 206 and r.getheader("Content-Range", "").startswith("bytes 0-65535/"):
                part.write_bytes(r.read(65536))
    offset = part.stat().st_size if part.exists() else 0
    statuses = []

    class Observed:
        def open(self, req, timeout):
            response = opener.open(req, timeout=max(90, timeout))
            statuses.append([req.get_header("Range"), response.status])
            return response

    for attempt in range(3):
        try:
            info = lib.install(name, spec["license"], spec["sha256"], opener=Observed())
        except (OSError, EOFError):
            if attempt >= 2:
                raise
            time.sleep(3 * (1+attempt))
        else:
            break
    if lib.load(name) != info:
        raise ValueError("model identity changed after download")
    print(json.dumps(dict(name=name, verified=info["sha256"], initial_bytes=offset,
                          requests=statuses, bytes=info["max_bytes"])), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name", choices=CATALOG)
    p.add_argument("--home", type=Path, required=True)
    p.add_argument("--context", type=int, default=32768)
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--prefill", type=int, default=256)
    a = p.parse_args()
    prepare(private_dir(a.home.resolve()), a.name, a.context, a.concurrency, a.prefill)
