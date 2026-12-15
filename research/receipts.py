"""Verify each indexed trial against the recorded CI digest offline."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1] / "evidence"


# These SHA-256 values cover both original GitHub archive receipts, including the
# ZIP digests, byte lengths, job IDs, raw ledger hashes and reconciliation commit.
# New runs have no such independent reference until their originals are checked.
ARCHIVES = {
    "codex-matched": ("9588465c7f960b02a083ba461734283eeb6c171e",
                    "2fba31eb6517e7efd05a7e1180b97d26b87e2e8ca086a32bcca555057e209124"),
    "codex-greedy": ("c5dd17e32c65b826583bbadae98aedd7e733469d",
                    "67593982e7ab72f21c703944dcc3f0e6d284ab670055f04b991f7acfbf74d7d9"),
    "codex-steps": ("bc6fa0f0e1e0f692557eb5bfb385b8acbed1b1cb",
                    "f2bf7c937473a5c13e7767da2e3e059957f7a596a1ba00c1598dbc20650695bf"),
    "guidance": ("891ca9226513ce97a8faf286902616a22c1c3d9d",
                 "acea095b052a84d54a61f149adcbb85c25dd5dfaa85d6edb161fd93ce694b948"),
    "intermediate": ("1f16f98cc89c8f0208bf13d29761e2cf5e771ceb",
                     "81e5eb0a39fa2cd480d00b5601396c064f86bc3fff3d44e8036ca4d63764a2f6"),
}


def verify_archived(study, revision, observations):
    """Require the exact published receipts when regrading the original draws."""
    expected, fingerprint = ARCHIVES[study]
    if revision == expected:
        data = json.dumps(observations, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        if hashlib.sha256(data).hexdigest() != fingerprint:
            raise ValueError("original archive receipts changed")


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
    for study, (original, _) in ARCHIVES.items():
        if original in revisions:
            from reflow.client import strict_json
            receipts = strict_json((root/"qualification"/f"{study}-records.json").read_bytes())
            verify_archived(study, original, receipts)
    if history:
        for rev in sorted(revisions):
            subprocess.run(["git","merge-base","--is-ancestor",rev,"HEAD"],check=True,cwd=root.parent)
    return dict(ledgers=len(metadata),records=count,source_revisions=len(revisions),
                retained_failed_jobs=sum(v["outcome"]=="failure" for v in metadata.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--history",action="store_true",help="require reachable source commits in a full clone")
    print(json.dumps(check(history=p.parse_args().history),sort_keys=True))
