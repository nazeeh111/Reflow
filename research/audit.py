"""Validate published paired trials from recorded answers, tasks, budgets and order."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess

from reflow.models import CATALOG
from .measure import identity
from .nvidia import ENGINE_SHA, grade
from .paired import Setup, analysis, jobs, rank, MAX_RSS, MAX_DELAY, MAX_SAMPLE_GAP, CONTEXT, SLOTS

ROOT = Path(__file__).resolve().parents[1]


def require(condition, description):
    if not condition:
        raise ValueError(description)


def verify_git(config):
    revision = config["revision"]
    require(isinstance(revision, str) and len(revision) == 40 and all(c in "0123456789abcdef" for c in revision),
            "missing source revision")
    paths = {**config["source"], **config.get("launch_source", {})}
    for name, expected in paths.items():
        path = name if "/" in name else f"research/{name}.py"
        require(path.endswith(".py") and ".." not in path and path.startswith(("reflow/", "tools/", "research/")),
                "unexpected source location")
        blob = subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=ROOT)
        require(hashlib.sha256(blob).hexdigest() == expected, "source drift for " + path)


def within_limits(phase, cfg):
    return bool(0 < phase.get("peak_rss", 0) <= cfg["max_rss"]
                and phase.get("rss_complete") and not phase.get("sampler_error")
                and phase.get("rss_samples", 0) >= 2
                and 0 <= phase["max_rss_gap_s"] <= cfg["max_rss_gap"]
                and phase["host_ms"]["n"] > 0 and phase["host_ms"]["p99"] is not None
                and 0 <= phase["host_ms"]["p99"] <= cfg["max_delay"])


def verify_phase(phase, tasks, cfg, *, launch=None):
    require(len(phase["rows"]) == len(tasks) == phase["arrivals"], "lost scheduled work")
    good = due = rejected = late = 0
    for row, task in zip(phase["rows"], tasks):
        require((row["id"], row["budget_ms"]) == (task["id"], task["budget_ms"]), "unmatched deadline")
        valid = False
        if row["status"] == "complete":
            text, calls = row["answer"]
            if cfg["version"] >= 2:
                ids = row["tool_ids"]
                require(isinstance(ids, list) and all(isinstance(x, str) and x.strip() for x in ids)
                        and len(ids) == len(calls) == len(set(ids)),
                        "invalid recorded tool identities")
            require(identity(row["answer"]) == row["output_hash"], "output hash mismatch")
            result = {"text": text, "calls": [dict(name=n, arguments=v) for n, v in calls]}
            valid = grade(result, task)
            require(row["input_tokens"] > 0 and 0 <= row["output_tokens"] <= task["body"]["max_tokens"],
                    "missing usage")
            if cfg.get("prompt_reuse") is False:
                require(row.get("cached_tokens") == 0, "reuse detected in disabled control")
            if row.get("cached_tokens") is not None:
                require(0 <= row["cached_tokens"] <= row["input_tokens"], "invalid prefix accounting")
        require(valid == row["correct"], "wrong grade")
        good += valid
        rejected += row["status"] == "rejected"
        interval = row["e2e_ms"]
        require(math.isfinite(interval) and interval >= 0, "invalid duration")
        dispatch = row.get("dispatch_wait_ms")
        if dispatch is not None:
            require(0 <= dispatch <= interval + .001, "delay exceeds end-to-end time")
        if row.get("first_ms") is not None:
            require(0 <= row["first_ms"] <= interval + .001, "invalid first event time")
        late += interval > task["budget_ms"]
        due += valid and interval <= task["budget_ms"]
    eligible = within_limits(phase, cfg) and (launch is None or within_limits(launch, cfg))
    require(eligible == phase["eligible"] and phase["correct"] == good and phase["on_time"] == due
            and phase["credited"] == (due if eligible else 0) and phase["rejected"] == rejected
            and phase["failed"] == len(tasks)-good and phase.get("late", late) == late,
            "incorrect phase score or resource gate")


def verify(records, git=False):
    cfg = records[0]["configuration"]
    require(records[-1] == {"verified_end": True}, "missing or failed terminal record")
    require(cfg["pin"] == ENGINE_SHA and cfg["weights"] == CATALOG[cfg["model"]]["sha256"]
            and cfg["context"] == CONTEXT and cfg["arrivals_per_wave"] == SLOTS
            and (cfg["max_rss"],cfg["max_delay"],cfg["max_rss_gap"]) == (MAX_RSS,MAX_DELAY,MAX_SAMPLE_GAP)
            and cfg["rounds"] == 5 and cfg["tuning_budget_s"] == 2
            and len(set(cfg["binary_hashes"])) == 2 and cfg["version"] in (1, 2, 3), "unmatched manifest")
    if git:
        verify_git(cfg)
    setups = [Setup(**s) for s in cfg["configurations"]]
    names = {s.name: s for s in setups}
    require(len(names) == len(setups), "duplicate candidate")
    frozen, controls = None, []
    observed = []
    used = set()
    active = None
    tasks = []
    index = -1
    order = []
    seen_training = []
    if cfg["version"] >= 2:
        from .frozen import exclude
        prior = ROOT / "evidence/serving/paired.jsonl"
        require(hashlib.sha256(prior.read_bytes()).hexdigest() == cfg["prior"], "prior ledger changed")
        used = exclude(prior)
        if cfg["version"] == 3:
            earlier = prior.with_name("frozen.jsonl")
            require(not cfg["prompt_reuse"] and hashlib.sha256(earlier.read_bytes()).hexdigest()
                    == cfg["prior_frozen"], "prior frozen set changed")
            used.update(exclude(earlier))
        require(cfg["excluded_bodies"] == len(used), "unseen set changed")
    for row in records[1:-1]:
        if "stage" in row:
            require(order and active and row["name"] == order.pop(0) and row["stage"] == active
                    and row["index"] == index and row["workload_id"] == identity(tasks)
                    and Setup(**row["settings"]) == names[row["name"]], "trial order or configuration drift")
            require([p["phase"] for p in row["phases"]] == ["cold", "warm"], "phase order")
            if row["failure"]:
                require(not any(p["eligible"] for p in row["phases"]), "failed worker credited")
            if cfg["version"] >= 2:
                require(row["snapshot_before"] == frozen["cache"], "unmatched kernel cache")
            for phase in row["phases"]:
                verify_phase(phase, tasks, cfg)
            if active == "tune":
                observed.append(row)
            continue
        require(not order, "missing trials")
        if "finalists" in row:
            require(frozen is None, "configuration refrozen")
            frozen = row
            stock = [s for s in setups if s.mode == "stock"]
            reflow = [s for s in setups if s.mode == "reflow"]
            if cfg["version"] == 1:
                require(seen_training == [3100, 3101] and len(observed) == 12, "incomplete training")
                chosen = [rank(group, observed).name for group in (stock, reflow)]
                require(frozen["comparisons"]["selected"] == chosen
                        and abs(sum(x["cost_s"] for x in observed)-row["tuning_seconds"]) < .001,
                        "selection or tuning cost changed")
            fixed = [Setup(m, 256, 1, None).name for m in ("stock", "reflow")]
            require(frozen["comparisons"]["fixed"] == fixed, "incorrect fixed pair")
            expected = list(dict.fromkeys(frozen["comparisons"].get("selected", []) + fixed))
            require(row["finalists"] == expected, "unexpected held-out arm")
            index = -1
        elif "direct_integrity" in row:
            require(frozen and index == -1, "late integrity control")
            controls.append(row["direct_integrity"])
            require(row["passed"] and row["repeat_count"] == 3, "failed or missing integrity checks")
            require([(r["repeat"],r["boundary"]) for r in row["results"]] ==
                    [(i, b) for i in range(3) for b in ("prefill","decode")], "incomplete controls")
            for test in row["results"]:
                point = test["observed"]
                hit = (0 < point["prefill"] < point["prompt"] if test["boundary"] == "prefill"
                       else point["visible_chunks"] >= 2)
                require(hit and test["expected"] == test["actual"]
                        and test["actual"]["completion_tokens"] >= 2 and test["passed"],
                        "invalid cancellation control")
        elif "jobs" in row:
            index += 1
            tasks = row["jobs"]
            if "tune_seed" in row:
                require(not frozen, "training after freeze")
                seen_training.append(row["tune_seed"])
                active = "tune"
                seed = row["tune_seed"]
                order = [n.name for pair in zip(setups[:3], setups[3:]) for n in pair]
            else:
                require(frozen and controls == frozen["finalists"], "missing freeze or control")
                seed = row["held_out"]
                active = "test"
                order = frozen["finalists"].copy()
                hashes = {identity(dict(j["body"], cache_prompt=True)) for j in tasks}
                require(len(hashes) == len(tasks) and used.isdisjoint(hashes), "duplicate held-out input")
            require(tasks == jobs(seed, cfg["model"], reuse=cfg.get("prompt_reuse", True)), "generator mismatch")
            used.update(identity(dict(j["body"], cache_prompt=True)) for j in tasks)
            if index % 2:
                order.reverse()
        else:
            raise ValueError("unexpected ledger record")
    require(not order and index + 1 == cfg["rounds"], "missing held-out trials")
    return analysis(records)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ledger", type=Path)
    ap.add_argument("--git", action="store_true", help="check recorded source blobs from full Git history")
    ap.add_argument("--summary", type=Path, help="require equality with this published summary")
    args = ap.parse_args()
    result = verify(list(map(json.loads,args.ledger.read_bytes().splitlines())), args.git)
    if args.summary:
        require(result == json.loads(args.summary.read_bytes()), "summary differs from reconstruction")
        print(json.dumps(result["matched_pairs"], indent=2))
    else:
        print(json.dumps(result, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
