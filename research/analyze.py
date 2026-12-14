"""Validate the raw ledger and compare only complete, matched CPU pairs."""
import argparse
import hashlib
import json
import math
import re
import statistics
from pathlib import Path

from .measure import distribution, file_hash, identity, paired_interval
from .replay_cpu import MODEL, POLICIES, RUNTIME, THREADS, workload


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def nonnegative(number):
    return type(number) in (int, float) and math.isfinite(number) and number >= 0


def count(number):
    return type(number) is int and number >= 0


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{1,16}", value)


def check_delay(delay):
    # Pulse samples were not retained. Check the necessary constraints of
    # measure.distribution's nearest ranks without synthesizing observations.
    n = delay["n"]
    fields = ("min", "p50", "p95", "p99", "max")
    values = [delay[k] for k in fields]
    verify(count(n), "invalid timer sample count")
    if not n:
        verify(values == [None] * 5, "timer values without samples")
        return
    verify(all(map(nonnegative, values)) and values == sorted(values), "invalid timer quantiles")
    ranks = [1, *(math.ceil(n * q) for q in (.50, .95, .99)), n]
    for i in range(1, len(ranks)):
        verify(ranks[i] != ranks[i-1] or values[i] == values[i-1], "inconsistent timer ranks")


def check_generation(row, task, policy, failure):
    status, tokens = row["status"], row["tokens"]
    queue, elapsed = row["queue_ms"], row["latency_ms"]
    correct = status == "complete" and row["output"] == task["expected"]
    verify(row["correct"] is correct and row["budget_ms"] == task["budget"]
           and nonnegative(queue) and nonnegative(elapsed) and queue <= elapsed
           and count(tokens) and tokens <= task["cap"], "incorrect scoring")
    if status != "complete":
        verify(tokens == 0 and row["output"] == "" and not row.get("ids") and not row.get("logits")
               and not row.get("itl_ms") and row.get("ttft_ms") is None and not row.get("hit"),
               "incomplete arrival with generation evidence")
        if status == "rejected":
            verify(queue >= task["budget"] and elapsed == queue, "invalid rejection")
        else:
            verify(failure is not None and status == failure, "unrecorded worker failure")
        return

    first, intervals = row["ttft_ms"], row["itl_ms"]
    verify(queue < task["budget"] and nonnegative(first) and queue <= first <= elapsed
           and len(intervals) == tokens - 1 and all(map(nonnegative, intervals))
           and abs(math.fsum([first, *intervals]) - elapsed) <= tokens * math.ulp(elapsed),
           "inconsistent token timing")
    verify(len(row["ids"]) == len(row["logits"]) == tokens > 0 and all(map(count, row["ids"]))
           and all(map(fingerprint, row["logits"])) and isinstance(row["output"], str),
           "invalid generation evidence")
    _, cache, _ = policy
    verify(count(row["prompt"]) and count(row["hit"]) and row["hit"] < row["prompt"]
           and (not row["hit"] or (cache and row["previous"])), "invalid prefix history")


def check_trial(trial, workload_record, config, slots=None):
    """Verify every reported rate and count, including any unpaired cold phase."""
    verify(workload_record["id"] == trial["workload_id"], "unmatched arrivals")
    tasks = {t["name"]: t for t in workload_record["workload"]}
    rows, summary, failure = trial["rows"], trial["summary"], trial["failure"]
    verify(sorted(tasks) == [r["name"] for r in rows], "lost, repeated or reordered arrival")
    verify(failure is None or (isinstance(failure, str) and failure.endswith("Error")),
           "invalid worker failure")
    wall = summary["wall_seconds"]
    verify(nonnegative(wall) and wall > 0 and nonnegative(trial["load_ms"])
           and trial["load_ms"] <= wall * 1000, "invalid phase duration")
    # The worker admits in arrival order, then serializes rows by name.
    # Rejections leave the previous completion on that slot intact.
    by_name = {r["name"]: r for r in rows}
    policy = config["policies"][trial["policy"]]
    if slots is None:
        slots = {}
    for name, task in tasks.items():
        row = by_name[name]
        check_generation(row, task, policy, failure)
        verify(row["latency_ms"] <= wall * 1000, "arrival exceeds phase duration")
        if row["status"] != failure:
            slot = row["slot"]
            verify(count(slot) and slot < policy[0] and row["previous"] == slots.get(slot),
                   "inconsistent slot history")
            if row["status"] == "complete":
                slots[slot] = name
    related = by_name["related"]
    reused = related.get("previous") == "sum" and related.get("hit", 0) >= 3
    verify(trial["intended_reuse"] is reused, "incorrect prefix reuse")

    limits, delay = config["budgets"], summary["host_wake_delay_ms"]
    check_delay(delay)
    rss = summary["peak_worker_rss_bytes"]
    verify(rss is None or count(rss), "invalid worker RSS")
    eligible = (failure is None and 0 < (rss or 0) <= limits["rss_limit"]
                and delay["p99"] is not None and delay["p99"] <= limits["delay_limit"])
    good = sum(r["correct"] for r in rows)
    timely = sum(r["correct"] and r["latency_ms"] <= r["budget_ms"] for r in rows)
    derived = {
        "arrivals": len(rows), "tasks": len(rows), "correct": good, "failures": len(rows) - good,
        "on_time": timely, "eligible": eligible, "credited": timely if eligible else 0,
        "late": sum(r["latency_ms"] > r["budget_ms"] for r in rows),
        "rejected": sum(r["status"] == "rejected" for r in rows),
        "correct_on_time_per_sec": timely / wall if eligible else 0,
        "tasks_per_sec": sum(r["status"] == "complete" for r in rows) / wall,
        "output_tokens_per_sec": sum(r["tokens"] for r in rows) / wall,
        "first_token_ms": distribution(r.get("ttft_ms") for r in rows),
        "queue_ms": distribution(r["queue_ms"] for r in rows),
        "latency_ms": distribution(r["latency_ms"] for r in rows),
        "inter_token_ms": distribution(x for r in rows for x in r.get("itl_ms", [])),
        "vram_bytes": None,
    }
    for field, value in derived.items():
        verify(field in summary and identity(value) == identity(summary[field]), f"incorrect {field}")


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
            verify(lost == [{"name": t["name"], "status": "interrupted", "credited": 0, "latency_ms": None}
                            for t in jobs], "interrupted arrivals changed")
            if orphan:
                verify((orphan["round"], orphan["threads"], orphan["policy"], orphan["phase"])
                       == expected[count] and orphan["workload_id"] == workloads[i]["id"]
                       and sorted(r["name"] for r in orphan["rows"]) == sorted(j["name"] for j in jobs),
                       "unpaired history changed")
                check_trial(orphan, workloads[i], records[0]["configuration"])
            interruptions.append(gap)
        prefix.update(encode(record))
        if "summary" in record:
            count += 1
    return interruptions


def analyze(records, check_source=True):
    try:
        return _analyze(records, check_source)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, StopIteration) as exc:
        raise ValueError(f"invalid CPU ledger structure ({type(exc).__name__})") from exc


def _analyze(records, check_source):
    setup = records[0]
    config = setup["configuration"]
    verify(identity(config) == setup["id"] and config["version"] == 2, "configuration drift")
    verify(config["weights"] == MODEL and config["runtime_source"] == RUNTIME
           and config["context"] == 512 and config["worker_slots"] == 2
           and config["budgets"] == {"rss_limit": 2 << 30, "delay_limit": 150}
           and config["threads"] and config["policies"]
           and all(list(THREADS[k]) == v for k, v in config["threads"].items())
           and all(list(POLICIES[k]) == v for k, v in config["policies"].items()),
           "wrong CPU control configuration")
    verify(count(config["integrity_runs"]) and 1 <= config["integrity_runs"] <= 10
           and count(config["rounds"]) and 1 <= config["rounds"] <= 100
           and type(config["integrity_only"]) is bool, "invalid trial count")
    if check_source:
        for key, file in (("harness", "replay_cpu.py"), ("metrics", "measure.py"), ("probe_source", "cpu_probe.cpp")):
            verify(file_hash(Path(__file__).with_name(file)) == config[key], f"{key} changed since run")
    verify(identity(records[-1]) == identity({"finished": True, "identities_stable": True}),
           "missing completion or identity drift")
    verify(config["seed_mode"] in ("drawn", "specified") and type(config["images"]) is dict
           and all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h)
                   for h in [config["binary"], *config["images"].values()]),
           "invalid CPU artifact inventory")
    integrity = [r for r in records if "integrity" in r]
    expected = [(rep, t) for rep in range(config["integrity_runs"]) for t in config["threads"]]
    verify([(r["repeat"], r["threads"]) for r in integrity] == expected, "missing integrity controls")
    for item in integrity:
        verify(item["integrity"] is True and item["greedy_equal"] is True
               and item["fingerprint_equal"] is True and item["cancel"]["kv_before"] > item["prompt"]
               and item["cancel"]["retained"] == item["partial"]["retained"] == 0
               and item["partial"]["kv_before"] == 2 and item["post_cancel_hits"] == [0, 0]
               and item["prefix_tokens"] >= 3, "failed KV control")
        for name in ("interrupted", "replay", "survivor", "reused", "prefill"):
            left, right = item["checks"][name]
            verify(len(left) == (3 if name == "survivor" else 2) and left == right,
                   "fresh-context mismatch")
            for token in left:
                verify(count(token["token"]) and fingerprint(token["fingerprint"])
                       and type(token["logit"]) in (int, float) and math.isfinite(token["logit"])
                       and token["slot"] == int(name == "survivor"), "invalid control token")
    if config["integrity_only"]:
        verify(len(records) == len(integrity) + 2, "unexpected timed records")
        return {"controls": len(integrity), "timed": False}
    rounds = config["rounds"]
    events = {"configuration", "integrity", "preparation_seconds", "workload",
              "summary", "interruption", "finished"}
    layout = [set(r) & events for r in records]
    phases = 2 * len(config["threads"]) * len(config["policies"])
    expected_layout = ([{"configuration"}] + [{"integrity"}] * len(integrity)
                       + [{"preparation_seconds"}] + ([{"workload"}] + [{"summary"}] * phases) * rounds
                       + [{"finished"}])
    verify([row for row in layout if row != {"interruption"}] == expected_layout,
           "unexpected or misplaced CPU record")
    preparation = records[1 + len(integrity)]["preparation_seconds"]
    verify(nonnegative(preparation), "invalid preparation duration")
    workloads = [r for r in records if "workload" in r]
    verify([w["round"] for w in workloads] == list(range(rounds)), "workload round count")
    for w in workloads:
        verify(type(w["seed"]) is int and w["seed"] == workloads[0]["seed"] + w["round"]
               and workload(w["seed"]) == w["workload"] and identity(w["workload"]) == w["id"],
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
    slots = {}
    for index, trial in enumerate(observations):
        if trial["phase"] == "cold":
            slots.clear()
        check_trial(trial, workloads[trial["round"]], config, slots)
        if trial["phase"] == "warm":
            cold = observations[index-1]
            before = cold["summary"]["peak_worker_rss_bytes"]
            after = trial["summary"]["peak_worker_rss_bytes"]
            verify((before or 0) <= (after or 0), "worker lifetime RSS fell between phases")
            verify(not cold["failure"] or trial["failure"], "warm trial after worker failure")
        groups.setdefault((trial["phase"], trial["threads"], trial["policy"]), []).append(trial)
    interruptions = interruptions_in(records, expected, workloads)
    controls = (not interruptions and rounds >= 5 and config["integrity_runs"] >= 3
                and config["seed_mode"] == "drawn" and arms[0][1] == "serial" and bool(config["images"]))
    out = {"manifest": setup["id"], "pairs": rounds, "held_out": config["seed_mode"] == "drawn",
           "integrity_trials": len(integrity), "backend_images_verified": bool(config["images"]),
           "scope": "local CPU next-token controls", "gains_claimed": False,
           "preparation_seconds": preparation,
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


def unique_fields(items):
    record = dict(items)
    verify(len(record) == len(items), "duplicate ledger field")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    try:
        with args.ledger.open(encoding="utf-8") as f:
            records = [json.loads(line, object_pairs_hook=unique_fields) for line in f]
            print(json.dumps(analyze(records), indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
