"""Validate the raw ledger and compare only complete, matched CPU pairs."""
import argparse
import hashlib
import json
import statistics
from pathlib import Path

from .measure import distribution, identity, paired_interval, file_hash
from .replay_cpu import workload


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def interruptions_in(records, expected, workloads):
    """Check the exact bytes of both the retained and interrupted prefixes."""
    prefix = hashlib.sha256()
    count = 0
    interruptions = []

    def encode(row):
        return (json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n").encode()

    for record in records:
        if "interruption" in record:
            gap = record["interruption"]
            orphan = gap.get("unpaired_cold")
            partial = prefix.copy()
            if orphan:
                partial.update(encode(orphan))
            verify(partial.hexdigest() == gap["partial_sha256"], "interruption prefix changed")
            verify(count % 2 == 0 and count < len(expected), "invalid interruption location")
            i, thread, policy, _ = expected[count]
            verify(gap["complete_phases"] == count + int(bool(orphan))
                   and gap["next_pair"] == [i, thread, policy] and gap["promotion"] is False
                   and gap.get("interrupted_phase", "cold") == ("warm" if orphan else "cold"),
                   "incorrect interrupted pair")
            jobs = workloads[i]["workload"]
            lost = gap.get("unobserved_arrivals", gap.get("unobserved_cold_arrivals", []))
            verify(lost == [dict(name=t["name"], status="interrupted", credited=0, latency_ms=None)
                            for t in jobs], "interrupted arrivals changed")
            if orphan:
                verify((orphan["round"], orphan["threads"], orphan["policy"], orphan["phase"])
                       == expected[count] and orphan["workload_id"] == workloads[i]["id"]
                       and sorted(r["name"] for r in orphan["rows"]) == sorted(j["name"] for j in jobs),
                       "unpaired history changed")
            interruptions.append(gap)
        prefix.update(encode(record))
        if "summary" in record:
            count += 1
    return interruptions


def analyze(records, check_source=True):
    setup = records[0]
    config = setup["configuration"]
    verify(identity(config) == setup["id"] and config["version"] == 2, "configuration drift")
    if check_source:
        for key, file in (("harness", "replay_cpu.py"), ("metrics", "measure.py"), ("probe_source", "cpu_probe.cpp")):
            verify(file_hash(Path(__file__).with_name(file)) == config[key], f"{key} changed since run")
    verify(records[-1] == {"finished": True, "identities_stable": True}, "missing completion or identity drift")
    integrity = [r for r in records if "integrity" in r]
    expected = [(rep, t) for rep in range(config["integrity_runs"]) for t in config["threads"]]
    verify([(r["repeat"], r["threads"]) for r in integrity] == expected, "missing integrity controls")
    for item in integrity:
        verify(item["integrity"] and item["cancel"]["kv_before"] > item["prompt"]
               and item["cancel"]["retained"] == item["partial"]["retained"] == 0
               and item["partial"]["kv_before"] == 2 and item["post_cancel_hits"] == [0, 0]
               and item["prefix_tokens"] >= 3, "failed KV control")
        for name in ("interrupted", "replay", "survivor", "reused", "prefill"):
            left, right = item["checks"][name]
            verify(len(left) >= 2 and left == right, "fresh-context mismatch")
    if config["integrity_only"]:
        return {"controls": len(integrity), "timed": False}
    rounds = config["rounds"]
    workloads = [r for r in records if "workload" in r]
    verify([w["round"] for w in workloads] == list(range(rounds)), "workload round count")
    for w in workloads:
        verify(workload(w["seed"]) == w["workload"] and identity(w["workload"]) == w["id"],
               "workload drift")
    order = config["order"]
    arms = [(t, p) for t in config["threads"] for p in config["policies"]]
    verify([[tuple(a) for a in row] for row in order] ==
           [arms[::(-1 if i % 2 else 1)] for i in range(rounds)], "unmatched order")
    expected = [(i, *a, phase) for i, row in enumerate(order) for a in row for phase in ("cold", "warm")]
    observations = [r for r in records if "summary" in r]
    verify([(r["round"], r["threads"], r["policy"], r["phase"]) for r in observations] == expected,
           "missing or reordered pair")
    groups = {}
    for trial in observations:
        w = workloads[trial["round"]]
        verify(w["id"] == trial["workload_id"], "unmatched arrivals")
        tasks = {t["name"]: t for t in w["workload"]}
        rows = trial["rows"]
        verify(sorted(tasks) == sorted(r["name"] for r in rows), "lost or repeated arrival")
        summary = trial["summary"]
        limits = config["budgets"]
        valid = (not trial["failure"] and 0 < (summary["peak_worker_rss_bytes"] or 0) <= limits["rss_limit"]
                 and summary["host_wake_delay_ms"]["p99"] is not None
                 and summary["host_wake_delay_ms"]["p99"] <= limits["delay_limit"])
        for r in rows:
            t = tasks[r["name"]]
            correct = r["status"] == "complete" and r["output"] == t["expected"]
            verify(correct == r["correct"] and r["budget_ms"] == t["budget"]
                   and 0 <= r["queue_ms"] <= r["latency_ms"] + 1 and 0 <= r["tokens"] <= t["cap"],
                   "incorrect scoring")
            if r["status"] == "complete":
                verify(len(r["ids"]) == len(r["logits"]) == r["tokens"] > 0 and
                       r["queue_ms"] <= r["ttft_ms"] <= r["latency_ms"], "invalid generation evidence")
                if not config["policies"][trial["policy"]][1]:
                    verify(r["hit"] == 0, "simple control used a retained prefix")
        good = sum(r["correct"] for r in rows)
        timely = sum(r["correct"] and r["latency_ms"] <= r["budget_ms"] for r in rows)
        verify(summary["tasks"] == len(rows) and good == summary["correct"]
               and summary["on_time"] == timely and valid == summary["eligible"]
               and summary["credited"] == (timely if valid else 0), "incorrect credit")
        groups.setdefault((trial["phase"], trial["threads"], trial["policy"]), []).append(trial)
    interruptions = interruptions_in(records, expected, workloads)
    controls = (not interruptions and rounds >= 5 and config["integrity_runs"] >= 3 and config["seed_mode"] == "drawn"
                and bool(config["images"]))
    out = {"manifest": setup["id"], "pairs": rounds, "held_out": config["seed_mode"] == "drawn",
           "integrity_trials": len(integrity), "backend_images_verified": bool(config["images"]),
           "scope": "local CPU next-token controls", "gains_claimed": False,
           "preparation_seconds": next(r["preparation_seconds"] for r in records if "preparation_seconds" in r),
           "tuning_payback": None, "phases": {}}
    out["interruptions"] = [{k: v for k, v in g.items() if k != "unpaired_cold"} for g in interruptions]
    out["unobserved_at_interruption"] = sum(
        len(i.get("unobserved_arrivals", i.get("unobserved_cold_arrivals", []))) for i in interruptions)
    out["unpaired_arrivals"] = sum(len(i["unpaired_cold"]["rows"]) for i in interruptions
                                    if i.get("unpaired_cold"))
    out["arrivals_including_interruption"] = (sum(len(o["rows"]) for o in observations)
                                             + out["unobserved_at_interruption"] + out["unpaired_arrivals"])
    for phase in ("cold", "warm"):
        baseline = groups[phase, *arms[0]]
        by_arm = {}
        for thread, policy in arms:
            g = groups[phase, thread, policy]
            summaries = [r["summary"] for r in g]
            all_rows = [row for r in g for row in r["rows"]]
            deltas = [r["summary"]["credited"] - b["summary"]["credited"] for r, b in zip(g, baseline)]
            ci = paired_interval(deltas)
            equal = all([(x["name"], x.get("ids")) for x in a["rows"]] ==
                        [(x["name"], x.get("ids")) for x in b["rows"]] for a, b in zip(g, baseline))
            # First offer by phase. Unknown results get zero. An orphaned cold
            # phase, when present, is the first cold observation of that pair.
            first = list(g)
            replaced = set()
            for gap in interruptions:
                i, t, p = gap["next_pair"]
                if (t, p) != (thread, policy) or i in replaced:
                    continue
                if gap.get("interrupted_phase", "cold") == phase:
                    first[i] = None
                    replaced.add(i)
                elif phase == "cold" and gap.get("unpaired_cold"):
                    first[i] = gap["unpaired_cold"]
                    replaced.add(i)
            first_correct = sum(x["summary"]["correct"] for x in first if x)
            first_credited = sum(x["summary"]["credited"] for x in first if x)
            first_unknown = sum(len(g[i]["rows"]) for i, row in enumerate(first) if row is None)
            common = []
            for a, b in zip(g, baseline):
                other = {r["name"]: r for r in b["rows"] if r["status"] == "complete"}
                common.extend((r, other[r["name"]]) for r in a["rows"]
                              if r["status"] == "complete" and r["name"] in other)
            exact = sum(all(a[k] == b[k] for k in ("ids", "logits", "output")) for a, b in common)
            reuse = sum(t["intended_reuse"] for t in g)
            eligible = all(r["summary"]["eligible"] for r in g + baseline)
            # Paired deltas are descriptive. With five pairs even a perfect
            # direction is insufficient for a two-sided sign test at 5%.
            by_arm[thread+"/"+policy] = {
                "runs": len(g), "valid_runs": sum(s["eligible"] for s in summaries),
                "tasks": len(all_rows), "correct": sum(s["correct"] for s in summaries),
                "on_time": sum(s["on_time"] for s in summaries), "credited": sum(s["credited"] for s in summaries),
                "failed": sum(s["failures"] for s in summaries), "late": sum(s["late"] for s in summaries),
                "rejected": sum(s["rejected"] for s in summaries), "prefix_exercised": reuse,
                "same_ids_including_missing": equal, "paired_credited_delta": deltas,
                "common_completions": len(common), "equal_tokens_text_and_logits": exact,
                "mean_credited_delta": statistics.mean(deltas), "paired_bootstrap_95": ci,
                "complete_pair_correct_rate": sum(x["correct"] for x in all_rows) / len(all_rows),
                "first_attempt_correct": first_correct, "first_attempt_credited": first_credited,
                "first_attempt_unknown": first_unknown, "first_try_correct_rate": first_correct / len(all_rows),
                "all_tasks_correct_runs": sum(s["tasks"] == s["correct"] for s in summaries),
                "repeatability_screen": bool(controls and eligible and equal and exact == len(common)
                                            and len(common) == len(all_rows) and min(deltas) > 0
                                            and ci and ci[0] > 0 and (not config["policies"][policy][1]
                                            or reuse == rounds)),
                "first_token_ms": distribution(r.get("ttft_ms") for r in all_rows),
                "queue_ms": distribution(r["queue_ms"] for r in all_rows),
                "latency_ms": distribution(r["latency_ms"] for r in all_rows),
                "inter_token_ms": distribution(x for r in all_rows for x in r.get("itl_ms", [])),
                "host_p99_ms": distribution(s["host_wake_delay_ms"]["p99"] for s in summaries),
                "load_ms": distribution(r["load_ms"] for r in g),
                **{k: distribution(s[k] for s in summaries)
                   for k in ("output_tokens_per_sec", "tasks_per_sec", "correct_on_time_per_sec",
                             "wall_seconds", "peak_worker_rss_bytes")},
            }
        out["phases"][phase] = by_arm
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    with args.ledger.open() as f:
        print(json.dumps(analyze(list(map(json.loads, f))), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
