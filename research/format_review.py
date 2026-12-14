"""Regrade the two fixed-worker studies together from their synthetic ledgers."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from .code_tasks import review
from .protocols import require

ROOT = Path(__file__).resolve().parents[1] / "evidence/serving"
REVISION = "0bb5a0fabed6bd22eb7141c63c4ff73a6015268d"
WORKER = "baf0ad6b1e149d443d02f2a91cdcc9f167f3326f8ef33d5d309d3cb4eea80128"
METRICS = ("arrivals", "reads", "reproductions", "exact_replies", "full_answer_present",
           "eligible", "late", "correct", "credits", "harness_errors", "api_calls",
           "failed_calls", "rejected_calls")


def grade(paths):
    seen = {r["input_sha256"] for name in ("code-startup-1", "code-startup-2", "code-1", "code-2")
            for r in map(json.loads, (ROOT / (name + ".jsonl")).read_bytes().splitlines()) if "code_draw" in r}
    require(len(seen) == 32 and len(paths) == 2, "missing controls or prompt study")
    panels = []
    for path in paths:
        data = path.read_bytes()
        records = list(map(json.loads, data.splitlines()))
        report = review(records)
        cfg = records[0]["configuration"]
        require(report["revision"] == REVISION and cfg["binaries"] == dict(plain=WORKER, checked=WORKER),
                "unexpected prompt study")
        draws = {r["input_sha256"] for r in records if "code_draw" in r}
        require(len(draws) == 8 and not seen.intersection(draws), "repeated case")
        seen.update(draws)
        require(re.fullmatch(r"[A-Za-z0-9 ()@._+-]{1,100}", cfg["hardware"]) is not None,
                "unexpected hardware label")
        phases = {}
        for label, phase in report["phases"].items():
            out = {k: phase[k] for k in ("comparison_available", "paired_95", "lost", "lost_correct",
                                         "first_wire", "first_before_examples")}
            for arm in ("plain", "checked"):
                out[arm] = {k: phase[arm][k] for k in METRICS}
                for metric, statistic in (("task_s","p95"), ("first_delta_ms","p95"), ("queue_ms","p95"),
                                          ("tokens_per_s","p50"), ("peak_rss","max"), ("wake_ms","max")):
                    out[arm][metric + "_" + statistic] = phase[arm][metric][statistic]
                rows = [r for block in records if block.get("run") == arm
                        for r in block["rows"] if r["phase"] == label]
                require(len(rows) == 8 and sum(r["credit"] for r in rows) == out[arm]["credits"]
                        and sum(r["result"].get("full_answer_present",False) for r in rows)
                        == out[arm]["full_answer_present"], "incorrect aggregate")
            phases[label] = out
        panels.append(dict(sha256=hashlib.sha256(data).hexdigest(), phases=phases,
                           hardware=cfg["hardware"], cpu_count=cfg["cpu_count"],
                           calibration_s=report["calibration_s"]))
    return panels


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs=2, type=Path)
    panels = grade(parser.parse_args().paths)
    for index, result in enumerate(panels, 1):
        print(f"::notice title=Panel {index}::" + json.dumps(result, sort_keys=True))
