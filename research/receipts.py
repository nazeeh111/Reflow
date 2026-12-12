"""Verify every published Linux trial against the recorded CI digest offline."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1] / "evidence"


def check(root=ROOT, *, history=False):
    metadata = json.loads((root/"runs.json").read_bytes())
    files = {p.relative_to(root).as_posix():p for folder in ("agent","serving")
             for p in (root/folder).glob("*.jsonl")}
    if not files or set(metadata)!=set(files):
        raise ValueError("unlisted or missing evidence")
    jobs = set()
    revisions = set()
    count = 0
    for name,path in files.items():
        record = metadata[name]
        data = path.read_bytes()
        lines = list(map(json.loads,data.splitlines()))
        head = lines[0].get("configuration",lines[0])
        revision = head.get("revision") or head.get("runner_commit")
        if (hashlib.sha256(data).hexdigest()!=record["sha256"] or len(lines)!=record["records"]
                or not re.fullmatch("[0-9a-f]{40}",revision) or revision!=record["revision"]
                or record["outcome"] not in ("failure","success") or record["job"] in jobs
                or not re.fullmatch("[a-z-]+[.]jsonl",record["artifact"])
                or any(type(record[k]) is not int or record[k]<=0 for k in ("job","run"))):
            raise ValueError("publication receipt mismatch for "+name)
        count += len(lines)
        jobs.add(record["job"])
        revisions.add(revision)
    if history:
        for rev in sorted(revisions):
            subprocess.run(["git","merge-base","--is-ancestor",rev,"HEAD"],check=True,cwd=root.parent)
    return dict(ledgers=len(metadata),records=count,source_revisions=len(revisions),
                retained_failed_jobs=sum(v["outcome"]=="failure" for v in metadata.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--history",action="store_true",help="require reachable source commits in a full clone")
    print(json.dumps(check(history=p.parse_args().history),sort_keys=True))
