"""Validate the raw ledger and compare only complete, matched CPU pairs."""
import argparse
import hashlib
import json
import math
import re
import statistics
from collections import deque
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


class LedgerFacts:
    """Facts shared by every observation of this recorder and vocabulary."""

    def __init__(self):
        self.raw = {}
        self.terminal = {}
        self.outputs = {}
        self.lengths = {}
        self.hits = {}

    @staticmethod
    def bind(table, key, value, field):
        verify(table.setdefault(key, value) == value, f"inconsistent {field}")

    def integrity(self, item, context):
        prompt, prefix = item["prompt"], item["prefix_tokens"]
        verify(item["integrity"] is True and item["greedy_equal"] is True
               and item["fingerprint_equal"] is True, "failed KV control")
        # Two samples consume the prompt and one generated token. The next
        # prompt must leave at least its final input token to compute logits.
        verify(count(prompt) and 0 < prompt < context and count(prefix)
               and 3 <= prefix <= min(prompt + 1, context - 2)
               and identity(item["cancel"]) == identity({"kv_before": prompt + 1, "retained": 0})
               and identity(item["partial"]) == identity({"kv_before": 2, "retained": 0})
               and identity(item["post_cancel_hits"]) == identity([0, 0]), "invalid cancellation or prefix")
        checks = item["checks"]
        for first, second in (("interrupted", "replay"), ("reused", "prefill")):
            verify(identity(checks[first][1]) == identity(checks[second][1]),
                   f"{first} and {second} disagree on their shared reference")
        for name in ("interrupted", "replay", "survivor", "reused", "prefill"):
            left, right = checks[name]
            survivor = name == "survivor"
            verify(isinstance(left, list) and len(left) == (3 if survivor else 2)
                   and identity(left) == identity(right), f"{name} fresh-context mismatch")
            for token in left:
                self.control(name, token)
        # integrity() uses the same first prompt and the same reuse pair on
        # each repetition. Only the first generated token is committed.
        self.prompt("1 + 2 = ", prompt, 0)
        first = checks["replay"][0][0]["token"]
        self.bind(self.hits, ("1 + 2 = ", (first,), "1 + 3 = "), prefix, "control prefix hit")

    def control(self, name, token):
        piece = token.get("bytes")
        verify(count(token.get("token")) and fingerprint(token.get("fingerprint"))
               and type(token.get("logit")) in (int, float) and math.isfinite(token["logit"])
               and count(token.get("slot")) and token["slot"] == int(name == "survivor")
               and type(token.get("eog")) is bool and isinstance(piece, str)
               and len(piece) <= 8192 and re.fullmatch(r"(?:[0-9a-f]{2})*", piece),
               f"invalid {name} control token")
        tid = token["token"]
        self.bind(self.raw, tid, piece, "control token bytes")
        self.bind(self.terminal, tid, token["eog"], "token end flag")
        # The recorder decodes each piece separately, including replacement
        # characters. Joining the raw bytes before decoding can change text.
        text = bytes.fromhex(piece).decode("utf-8", "replace")
        self.bind(self.outputs, (tid,), text, "token text")

    def prompt(self, text, length, hit, prior=None, generated=()):
        self.bind(self.lengths, text, length, "prompt length")
        if hit:
            # Retention can reset to zero. A positive hit is fixed by
            # the committed sequence and the new prompt.
            self.bind(self.hits, (prior, generated, text), hit, "positive prefix hit")
            if prior == text:
                verify(hit == length - 1, "short hit on identical prompt")

    def completion(self, tasks, row, previous):
        task = tasks[row["name"]]
        ids = tuple(row["ids"])
        self.bind(self.outputs, ids, row["output"], "token text")
        for tid in ids[:-1]:
            self.bind(self.terminal, tid, False, "token end flag")
        if len(ids) < task["cap"]:
            self.bind(self.terminal, ids[-1], True, "token end flag")

        self.prompt(task["prompt"], row["prompt"], row["hit"],
                    tasks[previous["name"]]["prompt"] if previous else None,
                    tuple(previous["ids"][:-1]) if previous else ())

    def reconcile_text(self):
        # The v2 generator emits at most two samples. Knowing either
        # decoded piece fixes the other. Leave ambiguous splits unresolved.
        pairs = [(ids, text) for ids, text in self.outputs.items() if len(ids) == 2]
        seen = -1
        while seen != len(self.outputs):
            seen = len(self.outputs)
            for (first, last), text in pairs:
                left, right = self.outputs.get((first,)), self.outputs.get((last,))
                if first == last:
                    left = text[:len(text) // 2]
                    self.bind(self.outputs, (first,), left, "repeated token text")
                if left is not None:
                    verify(text.startswith(left), "inconsistent first token text")
                    self.bind(self.outputs, (last,), text.removeprefix(left), "last token text")
                elif right is not None:
                    verify(text.endswith(right), "inconsistent last token text")
                    self.bind(self.outputs, (first,), text.removesuffix(right), "first token text")


def check_generation(row, task, policy, failure):
    status, tokens = row["status"], row["tokens"]
    queue, elapsed = row["queue_ms"], row["latency_ms"]
    correct = status == "complete" and row["output"] == task["expected"]
    verify(row["correct"] is correct and row["budget_ms"] == task["budget"]
           and nonnegative(queue) and nonnegative(elapsed) and queue <= elapsed
           and count(tokens) and tokens <= task["cap"], "incorrect scoring")
    if status != "complete":
        verify(tokens == 0 and row["output"] == "" and not row.get("ids") and not row.get("logits")
               and not row.get("itl_ms") and row.get("ttft_ms") is None
               and "hit" not in row and "prompt" not in row,
               "incomplete arrival with generation evidence")
        if status == "rejected":
            verify(queue >= task["budget"] and elapsed == queue, "invalid rejection")
        else:
            verify(failure is not None and status == failure, "unrecorded worker failure")
        return

    first, intervals = row["ttft_ms"], row["itl_ms"]
    verify(all(isinstance(row[k], list) for k in ("ids", "logits", "itl_ms")),
           "invalid generation arrays")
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


# Adding a scheduled offset back to a difference of clock readings can
# leave a few nanoseconds of error, even for samples in the same batch.
CLOCK_EPS_MS = 1e-5


def request_steps(row, offset, quantum):
    """Inputs consumed per launch and the clock of each reported sample."""
    pending = row["prompt"] - row["hit"]
    steps = deque()
    while pending > quantum:
        steps.append((quantum, None))
        pending -= quantum
    sample = offset + row["ttft_ms"]
    steps.append((pending, sample))
    # Each later sample consumes the preceding token. The last stays pending.
    for interval in row["itl_ms"]:
        sample += interval
        steps.append((1, sample))
    return steps


def check_launches(trial, work, policy, deadline, unfinished, context, admissions):
    launches, ready = trial["launches"], trial["load_ms"]
    width, _, quantum = policy
    verify(isinstance(launches, list), "invalid launch history")
    for launch in launches:
        batch, tokens = launch["batch"], launch["tokens"]
        verify(count(batch) and 1 <= batch <= width and count(tokens)
               and batch <= tokens <= batch * quantum and nonnegative(launch["ms"]),
               "invalid launch batch, token count or duration")
    # The probe prints process_ms with as few as six significant digits.
    # Use the lower bound when fitting those rounded durations to the clock.
    durations = [launch["ms"] * (1 - 5e-6) for launch in launches]
    verify(ready + math.fsum(durations) <= deadline + CLOCK_EPS_MS, "launches exceed phase duration")

    def check_busy(end, duration):
        # step() is synchronous. Only the final, known process interval
        # before a sample is certainly occupied. IPC time is unmeasured.
        verify(not any(end - duration + CLOCK_EPS_MS < t < end - CLOCK_EPS_MS for t in admissions),
               "admission or rejection during synchronous processing")

    if unfinished:
        # Each unexplained slot visit must consume 1..quantum inputs.
        visits = sum(item["batch"] for item in launches) - sum(len(steps) for _, _, steps in work)
        inputs = sum(item["tokens"] for item in launches) - sum(n for _, _, steps in work for n, _ in steps)
        max_prefill = math.ceil((context - 1) / quantum)
        # At failure at most one unfinished request per slot can have run.
        caps = sorted((task["cap"] for task in unfinished), reverse=True)[:width]
        max_visits = sum(max_prefill + cap - 1 for cap in caps)
        max_inputs = sum(min(context, context - 1 + cap - 1) for cap in caps)
        verify(0 <= visits <= max_visits and visits <= inputs <= min(visits * quantum, max_inputs),
               "launches inconsistent with surviving completions")
        if visits:
            # Unknown slot assignments prevent matching every sample to a
            # launch. Even the shortest possible duration must fit.
            shortest = min(durations)
            for _, _, steps in work:
                for _, sample in steps:
                    if sample is not None:
                        check_busy(sample, shortest)
            return

    active = {}
    earliest = ready
    for launch, elapsed in zip(launches, durations):
        # All live slots advance once. New admissions join in arrival order.
        added = launch["batch"] - len(active)
        verify(0 <= added <= len(work), "launch batch inconsistent with active slots")
        for _ in range(added):
            slot, admitted, steps = work.popleft()
            verify(slot not in active and admitted + CLOCK_EPS_MS >= earliest,
                   "launch overlaps earlier work")
            active[slot] = steps
            earliest = max(earliest, admitted)
        earliest += elapsed
        total, samples = 0, []
        for slot, steps in list(active.items()):
            size, sampled = steps.popleft()
            total += size
            if sampled is not None:
                samples.append(sampled)
            if not steps:
                del active[slot]
        verify(total == launch["tokens"], "launch tokens disagree with completed requests")
        if samples:
            verify(max(earliest, *samples) <= min(samples) + CLOCK_EPS_MS,
                   "launch duration or shared sample time is inconsistent")
            earliest = max(samples)
            check_busy(earliest, elapsed)
    verify(not active and not work, "missing launches for completed requests")


def check_schedule(trial, tasks, config, slots, deadline, facts):
    """Reconcile elapsed milliseconds and retained slots in one phase."""
    # Rows are saved by name, but slots are assigned in workload order.
    by_name = {r["name"]: r for r in trial["rows"]}
    failure = trial["failure"]
    policy = config["policies"][trial["policy"]]
    context = config["context"]
    if slots is None:
        slots = {}
    # An unfinished request loses its slot number. If we observed its
    # admission, it still holds one place until the worker stops.
    admissions = [trial["load_ms"]]
    free_at, work, unfinished = {}, deque(), []
    held = 0
    last_rejection = None
    for name, task in tasks.items():
        row = by_name[name]
        check_generation(row, task, policy, failure)
        start = task["at"] + row["queue_ms"]
        finish = task["at"] + row["latency_ms"]
        if row["status"] == failure:
            unfinished.append((task, row))
            if row["queue_ms"] == row["latency_ms"]:
                continue  # preserve() fills unobserved queue times this way
            verify(row["queue_ms"] < task["budget"], "invalid interrupted admission")

        busy = sum(end > start + CLOCK_EPS_MS for end in free_at.values())
        verify(start + CLOCK_EPS_MS >= admissions[-1] and busy + held < policy[0],
               f"{name} admitted before readiness or slot availability")
        admissions.append(start)
        if row["status"] == failure:
            held += 1
            continue

        slot = row["slot"]
        previous = slots.get(slot)
        verify(count(slot) and slot < policy[0] and row["previous"] == (previous and previous["name"]),
               "inconsistent slot history")
        verify(start + CLOCK_EPS_MS >= free_at.get(slot, 0), f"{name} admitted before slot availability")
        verify(finish <= deadline + CLOCK_EPS_MS, f"{name} exceeds phase duration")
        # The recorder scans the two slots in order. Slot zero may already
        # be busy or may have rejected the preceding arrival in this scan.
        if slot == 1 and not held and last_rejection != 0:
            verify(0 in free_at and free_at[0] + CLOCK_EPS_MS >= start,
                   f"{name} bypasses a free first slot")
        last_rejection = slot if row["status"] == "rejected" else None
        free_at[slot] = finish
        if row["status"] == "complete":
            retained = previous["prompt"] + previous["tokens"] - 1 if previous else 0
            verify(row["prompt"] < context and row["prompt"] + row["tokens"] - 1 <= context
                   and row["hit"] <= retained, f"{name} exceeds context or retained prefix")
            if facts is not None:
                facts.completion(tasks, row, previous)
            slots[slot] = row
            work.append((slot, start, request_steps(row, task["at"], policy[2])))

    if unfinished:
        # preserve() uses one time for all failed requests. Future arrivals
        # have zero latency and may fall beyond the phase wall time.
        stopped = max([admissions[-1], *free_at.values(),
                       *(t["at"] + r["latency_ms"] for t, r in unfinished if r["latency_ms"])])
        verify(stopped <= deadline + CLOCK_EPS_MS and all(
            abs(max(0, stopped - t["at"]) - r["latency_ms"]) <= CLOCK_EPS_MS for t, r in unfinished),
            "inconsistent worker failure time")
        deadline = stopped
    possible = [t for t, r in unfinished
                if t["at"] <= deadline + CLOCK_EPS_MS and r["queue_ms"] < t["budget"]]
    check_launches(trial, work, policy, deadline, possible, context, admissions)
    related = by_name["related"]
    reused = related.get("previous") == "sum" and related.get("hit", 0) >= 3
    verify(trial["intended_reuse"] is reused, "incorrect prefix reuse")


def check_trial(trial, workload_record, config, slots=None, facts=None):
    """Validate one phase. The ledger reader shares facts across phases."""
    verify(workload_record["id"] == trial["workload_id"], "unmatched arrivals")
    tasks = {t["name"]: t for t in workload_record["workload"]}
    rows, summary, failure = trial["rows"], trial["summary"], trial["failure"]
    verify(sorted(tasks) == [r["name"] for r in rows], "lost, repeated or reordered arrival")
    verify(failure is None or (isinstance(failure, str) and failure.endswith("Error")),
           "invalid worker failure")
    wall = summary["wall_seconds"]
    verify(nonnegative(wall) and wall > 0 and nonnegative(trial["load_ms"])
           and trial["load_ms"] <= wall * 1000, "invalid phase duration")
    check_schedule(trial, tasks, config, slots, wall * 1000, facts)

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


def interruptions_in(records, expected, workloads, facts):
    """Check the exact bytes of both the retained and interrupted prefixes."""
    prefix = hashlib.sha256()
    count = draws = 0
    interruptions = []

    def encode(row):
        return (json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n").encode()

    for record in records:
        if "workload" in record:
            draws += 1
        if "interruption" in record:
            gap = record["interruption"]
            orphan = gap.get("unpaired_cold")
            fields = {"unobserved_arrivals", "unobserved_cold_arrivals"} & gap.keys()
            verify(len(fields) == 1, "expected exactly one interruption arrival list")
            if orphan is not None:
                verify(isinstance(orphan, dict) and orphan and "unobserved_arrivals" in fields,
                       "retained cold phase conflicts with interruption arrivals")
            partial = prefix.copy()
            if orphan:
                partial.update(encode(orphan))
            verify(partial.hexdigest() == gap["partial_sha256"], "interruption prefix changed")
            verify(count % 2 == 0 and count < len(expected), "invalid interruption location")
            i, thread, policy, _ = expected[count]
            # A later cold gap may precede its draw, but the resume writer
            # already needs the initial seed and any retained cold workload.
            verify(draws and (not orphan or i < draws), "interruption before required workload draw")
            verify(gap["complete_phases"] == count + int(bool(orphan))
                   and gap["next_pair"] == [i, thread, policy] and gap["promotion"] is False
                   and gap.get("interrupted_phase", "cold") == ("warm" if orphan else "cold"),
                   "incorrect interrupted pair")
            jobs = workloads[i]["workload"]
            lost = gap[fields.pop()]
            expected_lost = [{"name": t["name"], "status": "interrupted", "credited": 0,
                              "latency_ms": None} for t in jobs]
            verify(identity(lost) == identity(expected_lost), "interrupted arrivals changed")
            if orphan:
                verify((orphan["round"], orphan["threads"], orphan["policy"], orphan["phase"])
                       == expected[count], "unpaired history changed")
                check_trial(orphan, workloads[i], records[0]["configuration"], facts=facts)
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
    verify(identity(config) == setup["id"], "configuration drift")
    fixed = {
        "version": 2, "weights": MODEL, "runtime_source": RUNTIME,
        "decoding": "greedy", "quantization": "Q4_K_M", "filesystem_cache": "uncontrolled",
        "rss_scope": "worker process lifetime, including cold phase",
        "context": 512, "worker_slots": 2, "budgets": {"rss_limit": 2 << 30, "delay_limit": 150},
    }
    for key, value in fixed.items():
        verify(identity(config.get(key)) == identity(value), f"wrong CPU control configuration: {key}")
    verify(nonnegative(config.get("timeout")) and 0 < config["timeout"] <= 900,
           "invalid CPU configuration timeout")
    for key, choices in (("threads", THREADS), ("policies", POLICIES)):
        verify(config[key] and all(k in choices and identity(choices[k]) == identity(v)
                                   for k, v in config[key].items()),
               f"wrong CPU control configuration: {key}")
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
    facts = LedgerFacts()
    for item in integrity:
        facts.integrity(item, config["context"])
    rounds = config["rounds"]
    order = config["order"]
    arms = [(t, p) for t in config["threads"] for p in config["policies"]]
    verify([[tuple(a) for a in row] for row in order] ==
           [arms[::(-1 if i % 2 else 1)] for i in range(rounds)], "unmatched order")
    if config["integrity_only"]:
        verify(len(records) == len(integrity) + 2, "unexpected timed records")
        return {"controls": len(integrity), "timed": False}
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
    if config["seed_mode"] == "drawn":
        verify(count(workloads[0]["seed"]) and workloads[0]["seed"] < 2**63, "invalid drawn seed")
    for w in workloads:
        verify(type(w["seed"]) is int and w["seed"] == workloads[0]["seed"] + w["round"]
               and identity(workload(w["seed"])) == identity(w["workload"]) == w["id"],
               "workload drift")
    expected = [(i, *a, phase) for i, row in enumerate(order) for a in row for phase in ("cold", "warm")]
    observations = [r for r in records if "summary" in r]
    verify([(r["round"], r["threads"], r["policy"], r["phase"]) for r in observations] == expected,
           "missing or reordered pair")
    groups = {}
    slots = {}
    for index, trial in enumerate(observations):
        if trial["phase"] == "cold":
            slots.clear()
        check_trial(trial, workloads[trial["round"]], config, slots, facts)
        if trial["phase"] == "warm":
            cold = observations[index-1]
            before = cold["summary"]["peak_worker_rss_bytes"]
            after = trial["summary"]["peak_worker_rss_bytes"]
            if cold["failure"]:
                verify(before == after, "worker peak changed after cold failure")
                verify(trial["failure"] == "RuntimeError" and trial["load_ms"] == 0
                       and not trial["launches"] and all(
                           row["status"] == trial["failure"] and row["queue_ms"] == row["latency_ms"]
                           for row in trial["rows"]),
                       "warm trial after worker failure")
            else:
                verify((before or 0) <= (after or 0), "worker lifetime RSS fell between phases")
        groups.setdefault((trial["phase"], trial["threads"], trial["policy"]), []).append(trial)
    interruptions = interruptions_in(records, expected, workloads, facts)
    facts.reconcile_text()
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
