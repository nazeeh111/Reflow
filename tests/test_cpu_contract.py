"""Mutation controls for the CPU analyzer. No inference or worker launch."""
import hashlib
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from research.analyze import analyze, unique_fields
from research.measure import distribution, identity, summarize
from research.replay_cpu import preserve

DATA = Path(__file__).resolve().parents[1] / "evidence/mac"


def ledger(name):
    return list(map(json.loads, (DATA / f"{name}.jsonl").read_bytes().splitlines()))


def renew_partial_hash(history, index):
    gap = history[index]["interruption"]
    prefix = history[:index]
    if gap.get("unpaired_cold"):
        prefix.append(gap["unpaired_cold"])
    encoded = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in prefix)
    gap["partial_sha256"] = hashlib.sha256(encoded.encode()).hexdigest()


def insert_gap(history, index, run, retained):
    tasks = next(r["workload"] for r in history if "workload" in r and r["round"] == run)
    gap = {
        "complete_phases": sum("phase" in r for r in history[:index]) + int(bool(retained)),
        "next_pair": [run, *history[0]["configuration"]["order"][run][0]],
        "unpaired_cold": retained, "interrupted_phase": "warm" if retained else "cold",
        "reason": "synthetic gap", "gap_seconds": None, "promotion": False,
        "unobserved_arrivals": [{"name": t["name"], "status": "interrupted", "credited": 0,
                                 "latency_ms": None} for t in tasks],
    }
    history.insert(index, {"interruption": gap})
    for i in range(index, len(history)):
        if "interruption" in history[i]:
            renew_partial_hash(history, i)


class CPUContract(unittest.TestCase):
    def test_recompute_both_phase_summaries(self):
        history = ledger("candidate")
        for phase in ("cold", "warm"):
            for key in ("tasks", "arrivals", "failures", "correct", "on_time", "credited", "late",
                        "rejected", "tasks_per_sec", "correct_on_time_per_sec", "output_tokens_per_sec",
                        "queue_ms", "first_token_ms", "inter_token_ms", "latency_ms"):
                altered = deepcopy(history)
                s = next(r["summary"] for r in altered if r.get("phase") == phase)
                if isinstance(s[key], dict):
                    s[key]["p95"] = -1
                else:
                    s[key] += 1
                with self.subTest(phase=phase, field=key), self.assertRaises(ValueError):
                    analyze(altered)

    def test_impossible_timings_reuse_and_controls(self):
        history = ledger("candidate")
        for field in ("integrity", "greedy_equal", "fingerprint_equal"):
            altered = deepcopy(history)
            altered[1][field] = False
            with self.assertRaises(ValueError):
                analyze(altered)
        for change in (
            lambda t: t.update(load_ms=-1),
            lambda t: t.update(intended_reuse=False),
            lambda t: t["rows"][0].update(status="lost"),
            lambda t: t["rows"][0].update(itl_ms=[-1]),
            lambda t: t["rows"][0].update(previous="sum"),
            lambda t: t["rows"][0].update(tokens=True),
            lambda t: t["summary"].update(wall_seconds=0),
            lambda t: t["summary"].update(wall_seconds=float("inf")),
            lambda t: t["summary"]["host_wake_delay_ms"].update(n=0),
            lambda t: t["summary"]["host_wake_delay_ms"].update(p99=-1),
        ):
            altered = deepcopy(history)
            change(next(t for t in altered if t.get("phase") == "cold"))
            with self.assertRaises(ValueError):
                analyze(altered)
        warm = next(t for t in history if t.get("phase") == "warm")
        warm["summary"]["peak_worker_rss_bytes"] -= 1
        with self.assertRaisesRegex(ValueError, "lifetime RSS"):
            analyze(history)

    def test_missing_timer_samples_disqualify_without_losing_arrivals(self):
        history = ledger("candidate")
        phase = next(r for r in history if r.get("phase") == "cold")
        summary = phase["summary"]
        summary["host_wake_delay_ms"] = dict.fromkeys(summary["host_wake_delay_ms"])
        summary["host_wake_delay_ms"]["n"] = 0
        summary.update(eligible=False, credited=0, correct_on_time_per_sec=0)
        result = analyze(history)
        self.assertEqual(result["arrivals_including_interruption"], 10)
        self.assertEqual(result["phases"]["cold"]["split/prefix"]["valid_runs"], 0)

    def test_orphan_scoring_is_checked_even_with_updated_prefix(self):
        history = ledger("replay")
        index = next(i for i, r in enumerate(history) if r.get("interruption", {}).get("unpaired_cold"))
        gap = history[index]["interruption"]
        orphan = gap["unpaired_cold"]
        orphan["summary"]["credited"] += 5
        renew_partial_hash(history, index)
        with self.assertRaisesRegex(ValueError, "credited"):
            analyze(history)

    def test_frozen_setup_and_record_order(self):
        for patch in ({"budgets": {"rss_limit": 1 << 42, "delay_limit": 150}},
                      {"context": 4096}, {"policies": {"prefix": [2, True, 64]}}):
            history = ledger("candidate")
            history[0]["configuration"].update(patch)
            history[0]["id"] = identity(history[0]["configuration"])
            with self.assertRaisesRegex(ValueError, "configuration"):
                analyze(history)
        history = ledger("candidate")
        history.insert(-1, {"preparation_seconds": 0})
        with self.assertRaises(ValueError):
            analyze(history)
        with self.assertRaises(ValueError):
            json.loads('{"correct": true, "correct": false}', object_pairs_hook=unique_fields)


def phase(history, name="cold"):
    return next(item for item in history if item.get("phase") == name)


def arrivals(trial):
    return {row["name"]: row for row in trial["rows"]}


def refresh_summary(history, trial, wall_ms):
    """Keep dependent rates consistent with the synthetic timing history."""
    trial["summary"] = summarize(
        trial["rows"], wall_ms / 1000, SimpleNamespace(delay=[1]),
        trial["summary"]["peak_worker_rss_bytes"], **history[0]["configuration"]["budgets"])
    if trial["failure"]:
        trial["summary"].update(eligible=False, credited=0, correct_on_time_per_sec=0)


class RecorderConsistency(unittest.TestCase):
    def test_admission_and_deadline_include_arrival_offset(self):
        history = ledger("candidate")
        cold = phase(history)
        cold["load_ms"] = 10_000
        with self.assertRaisesRegex(ValueError, "readiness"):
            analyze(history)
        for queue in (0, 50_000):
            history = ledger("candidate")
            cold = phase(history)
            arrivals(cold)["related"]["queue_ms"] = queue
            cold["summary"]["queue_ms"] = distribution(r["queue_ms"] for r in cold["rows"])
            with self.assertRaisesRegex(ValueError, "slot availability"):
                analyze(history)
        for name, end, job in (("candidate", 227_200, "sequence"), ("recheck", 299_811.01, "code")):
            history = ledger(name)
            refresh_summary(history, phase(history), end)
            with self.assertRaisesRegex(ValueError, job + " exceeds"):
                analyze(history)

    def test_allow_clock_subtraction_and_printed_process_rounding(self):
        history = ledger("candidate")
        cold = phase(history)
        rows = arrivals(cold)
        rows["sum"]["queue_ms"] = cold["load_ms"] - 1e-6
        cold["summary"]["queue_ms"] = distribution(r["queue_ms"] for r in cold["rows"])
        span = rows["sum"]["ttft_ms"] - rows["json"]["queue_ms"]
        cold["launches"][0]["ms"] = round(span, 1)
        self.assertEqual(analyze(history)["arrivals_including_interruption"], 10)

    def test_launch_inputs_and_process_times_cannot_be_shifted_between_batches(self):
        for key, amount in (("tokens", 1), ("ms", 10)):
            history = ledger("candidate")
            launches = phase(history)["launches"]
            launches[0][key] += amount
            launches[-1][key] -= amount
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "launch"):
                analyze(history)
        for patch in ({"batch": 3}, {"batch": True}, {"tokens": 1}, {"ms": -1}, {"ms": float("inf")}):
            history = ledger("candidate")
            phase(history)["launches"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, "launch"):
                analyze(history)
        history = ledger("candidate")
        phase(history)["launches"] = []
        with self.assertRaisesRegex(ValueError, "missing launches"):
            analyze(history)

    def test_prefix_accounting_and_retained_context(self):
        for patch in ({"hit": 2}, {"prompt": 512}, {"prompt": 11, "hit": 8}):
            history = ledger("candidate")
            cold = phase(history)
            row = arrivals(cold)["related"]
            row.update(patch)
            cold["intended_reuse"] = row["hit"] >= 3
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, "launch|context"):
                analyze(history)

    def test_retained_limit_and_slot_order_cross_the_cold_warm_boundary(self):
        history = ledger("candidate")
        warm = phase(history, "warm")
        # The previous cold code request committed six inputs, so this
        # cannot be seven reused tokens even after adjusting the launch.
        arrivals(warm)["json"]["hit"] = 7
        warm["launches"][0]["tokens"] -= 7
        with self.assertRaisesRegex(ValueError, "retained prefix"):
            analyze(history)
        history = ledger("candidate")
        for name in ("cold", "warm"):
            for row in phase(history, name)["rows"]:
                row["slot"] = 1 - row["slot"]
        with self.assertRaisesRegex(ValueError, "free first slot"):
            analyze(history)

    def test_partial_failure_keeps_admitted_work_and_zeroes_future_arrivals(self):
        history = ledger("candidate")
        tasks = next(r["workload"] for r in history if "workload" in r)
        cold, warm = phase(history), phase(history, "warm")
        old = arrivals(cold)
        # One launch produced sum and the first JSON token. The failure
        # discarded the incomplete row while retaining the full launch.
        queues = {"json": old["json"]["queue_ms"]}
        kept = preserve([old["sum"]], queues, tasks, 88_750, "TimeoutError")
        cold.update(rows=kept, failure="TimeoutError", intended_reuse=False,
                    launches=cold["launches"][:1])
        refresh_summary(history, cold, 88_751)
        warm.update(rows=preserve([], {}, tasks, .01, "RuntimeError"), load_ms=0,
                    launches=[], failure="RuntimeError", intended_reuse=False)
        warm["summary"]["peak_worker_rss_bytes"] = cold["summary"]["peak_worker_rss_bytes"]
        refresh_summary(history, warm, .02)
        result = analyze(history)
        self.assertEqual(result["arrivals_including_interruption"], 10)
        self.assertEqual(result["phases"]["cold"]["split/prefix"]["credited"], 0)
        self.assertEqual(arrivals(warm)["code"]["latency_ms"], 0)
        for batch, tokens in ((2, 5), (2, 6), (1, 17)):
            altered = deepcopy(history)
            phase(altered)["launches"][0].update(batch=batch, tokens=tokens)
            with self.assertRaisesRegex(ValueError, "surviving completions"):
                analyze(altered)
        warm["summary"]["peak_worker_rss_bytes"] += 1
        with self.assertRaisesRegex(ValueError, "worker peak"):
            analyze(history)
        warm["summary"]["peak_worker_rss_bytes"] -= 1
        inactive = deepcopy(history)
        dead = phase(inactive, "warm")
        arrivals(dead)["json"]["queue_ms"] = 0
        refresh_summary(inactive, dead, .02)
        with self.assertRaisesRegex(ValueError, "warm trial"):
            analyze(inactive)
        arrivals(cold)["related"]["queue_ms"] = 88_000
        refresh_summary(history, cold, 88_751)
        with self.assertRaisesRegex(ValueError, "slot availability"):
            analyze(history)

    def test_controls_require_typed_tokens_and_shared_references(self):
        for key, value in (("bytes", "1"), ("bytes", "xy"), ("eog", 0),
                           ("token", True), ("slot", True), ("logit", False)):
            history = ledger("candidate")
            for side in history[1]["checks"]["survivor"]:
                side[0][key] = value
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "control token"):
                analyze(history)
        history = ledger("candidate")
        for side in history[1]["checks"]["survivor"]:
            del side[0]["bytes"], side[0]["eog"]
        with self.assertRaisesRegex(ValueError, "control token"):
            analyze(history)
        for key in ("replay", "prefill"):
            history = ledger("candidate")
            for side in history[1]["checks"][key]:
                side[0]["token"] += 1
            with self.assertRaisesRegex(ValueError, "shared reference"):
                analyze(history)

    def test_cancellation_boundary_and_control_prefix(self):
        for patch in ({"prefix_tokens": 600}, {"prefix_tokens": 8}, {"prompt": 5},
                      {"cancel": {"kv_before": 520, "retained": 0}}, {"post_cancel_hits": [False, 0]}):
            history = ledger("candidate")
            history[1].update(patch)
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, "cancellation"):
                analyze(history)

    def test_each_interruption_has_one_appropriate_arrival_list(self):
        history = ledger("replay")
        i = next(i for i, r in enumerate(history) if r.get("interruption", {}).get("unpaired_cold"))
        gap = history[i]["interruption"]
        gap["unobserved_cold_arrivals"] = gap["unobserved_arrivals"]
        with self.assertRaisesRegex(ValueError, "one interruption"):
            analyze(history)
        del gap["unobserved_arrivals"]
        with self.assertRaisesRegex(ValueError, "retained cold"):
            analyze(history)
        gap["unobserved_arrivals"] = gap.pop("unobserved_cold_arrivals")
        orphan = gap["unpaired_cold"]
        orphan["launches"] = []
        renew_partial_hash(history, i)
        with self.assertRaisesRegex(ValueError, "missing launches"):
            analyze(history)

    def test_modern_cold_gap_and_legacy_cold_gap_account_for_the_same_arrivals(self):
        history = ledger("replay")
        first, second = [i for i, r in enumerate(history) if "interruption" in r]
        gap = history[first]["interruption"]
        gap.update(interrupted_phase="cold", unpaired_cold=None,
                   unobserved_arrivals=gap.pop("unobserved_cold_arrivals"))
        renew_partial_hash(history, second)
        result = analyze(history)
        self.assertEqual((result["arrivals_including_interruption"], result["unobserved_at_interruption"],
                          result["unpaired_arrivals"]), (215, 10, 5))

    def test_rehashed_recorder_settings(self):
        for key, value in (("decoding", "sampling"), ("quantization", "fp32"), ("timeout", -1),
                           ("timeout", 0), ("timeout", 901), ("timeout", True),
                           ("filesystem_cache", "controlled"), ("rss_scope", "phase")):
            history = ledger("candidate")
            history[0]["configuration"][key] = value
            history[0]["id"] = identity(history[0]["configuration"])
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "configuration"):
                analyze(history)

    def test_identical_ids_cannot_change_text_or_deadline_credit(self):
        history = ledger("replay")
        warm = next(t for t in history if t.get("phase") == "warm"
                    and t["round"] == 4 and t["policy"] == "serial")
        row = arrivals(warm)["sum"]
        self.assertEqual((row["ids"], row["output"]), ([21], "6"))
        row.update(output="7", correct=False)
        refresh_summary(history, warm, warm["summary"]["wall_seconds"] * 1000)
        with self.assertRaisesRegex(ValueError, "token text"):
            analyze(history)
        # A genuinely different sampled ID may give a different answer.
        row["ids"] = [777]
        self.assertEqual(analyze(history)["phases"]["warm"]["split/serial"]["credited"], 3)

    def test_control_pieces_decode_independently_even_across_byte_boundaries(self):
        history = ledger("candidate")
        for side in history[1]["checks"]["survivor"]:
            side[0].update(token=700, bytes="c3")
            side[1].update(token=701, bytes="a9")
        row = arrivals(phase(history))["json"]
        row.update(ids=[700, 701], output="\ufffd\ufffd")
        analyze(history)
        row["output"] = "é"  # Only if the bytes had been joined first.
        with self.assertRaisesRegex(ValueError, "token text"):
            analyze(history)

    def test_early_terminal_is_possible_without_a_known_end_flag(self):
        history = ledger("recheck")
        cold = phase(history)
        rows = arrivals(cold)
        row = rows["json"]
        row.update(tokens=1, ids=[777], logits=row["logits"][:1], itl_ms=[],
                   latency_ms=row["ttft_ms"], output="?")
        cold["launches"] = cold["launches"][:1]
        # Both slots are free after the first sample in this control.
        rows["sequence"].update(slot=1, previous="json")
        rows["code"].update(slot=0, previous=None)
        refresh_summary(history, cold, cold["summary"]["wall_seconds"] * 1000)
        analyze(history)
        # 18 is nonterminal in a control. The warm JSON output continues
        # after 20, so 20 cannot be a terminal token either.
        for token, output in ((18, "3"), (20, "5")):
            row.update(ids=[token], output=output)
            with self.assertRaisesRegex(ValueError, "token end flag"):
                analyze(history)

    def test_control_vocabulary_is_shared_by_repetitions(self):
        for key, value in (("bytes", "00"), ("eog", True)):
            history = ledger("candidate")
            for side in history[1]["checks"]["survivor"]:
                side[0][key] = value
            with self.assertRaisesRegex(ValueError, "control token bytes|token end flag"):
                analyze(history)

    def test_consistent_launch_totals_cannot_mask_changed_prompt_identity(self):
        for prompt, hit in ((5, 2), (6, 2), (6, 0)):
            history = ledger("candidate")
            cold = phase(history)
            arrivals(cold)["related"].update(prompt=prompt, hit=hit)
            cold["launches"][1]["tokens"] = prompt - hit + 1
            cold["intended_reuse"] = False
            if hit:
                with self.assertRaisesRegex(ValueError, "prompt length|positive prefix hit"):
                    analyze(history)
            else:
                self.assertEqual(analyze(history)["phases"]["cold"]["split/prefix"]["prefix_exercised"], 0)

    def test_same_prompt_reuses_all_but_last_input_or_resets(self):
        for hit in (9, 0):
            history = ledger("recheck")
            warm = phase(history, "warm")
            arrivals(warm)["json"]["hit"] = hit
            warm["launches"][0]["tokens"] += 10 - hit
            if hit:
                with self.assertRaisesRegex(ValueError, "identical prompt"):
                    analyze(history)
            else:
                analyze(history)

    def test_rejection_cannot_occur_while_recorder_is_blocked(self):
        history = ledger("recheck")
        cold = phase(history)
        arrivals(cold)["related"].update(queue_ms=120001, latency_ms=120001)
        refresh_summary(history, cold, cold["summary"]["wall_seconds"] * 1000)
        with self.assertRaisesRegex(ValueError, "synchronous processing"):
            analyze(history)

    def test_resume_needs_initial_draw_and_any_retained_workload(self):
        for retained in (True, False):
            history = ledger("candidate")
            draw = next(i for i, r in enumerate(history) if "workload" in r)
            insert_gap(history, draw, 0, deepcopy(phase(history)) if retained else None)
            with self.assertRaisesRegex(ValueError, "workload draw"):
                analyze(history)
        history = ledger("candidate")
        insert_gap(history, history.index(phase(history)), 0, deepcopy(phase(history)))
        self.assertEqual(analyze(history)["arrivals_including_interruption"], 20)

    def test_later_cold_gap_can_precede_its_own_draw(self):
        history = ledger("replay")
        draw = next(i for i, r in enumerate(history) if "workload" in r and r["round"] == 4)
        insert_gap(history, draw, 4, None)
        self.assertEqual(analyze(history)["unobserved_at_interruption"], 15)
