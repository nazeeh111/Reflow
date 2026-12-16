"""Regrade two pinned CPU recordings. No weights, downloads or model execution."""
from hashlib import sha256
import json
from pathlib import Path

from research.analyze import analyze, unique_fields
from .verify_preview import BUILD, CHECKS, PACKAGES, PUBLICATION, SOURCE, check_receipt, require

HERE = Path(__file__).resolve().parent


def pinned(path, digest):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == digest, "Recording changed at " + path.name)
    return raw


def ledger(path, digest):
    data = [json.loads(line, object_pairs_hook=unique_fields)
            for line in pinned(path, digest).splitlines()]
    analyze(data)
    require(len(data) == 9, "Unexpected recording length")
    return data


def check_paths(paths, entry):
    raw = json.dumps(paths, sort_keys=True, separators=(",", ":")).encode("ascii")
    require(len(paths) == entry["files"] and sha256(raw).hexdigest() == entry["digest"],
            "File list differs from the published inventory")


def inventories():
    files = json.loads(pinned(HERE / "files.json",
                              "263c8a3c84c836c383adf63342e18027e8a79cf34104f27b88d2cc30c1cc87af"),
                       object_pairs_hook=unique_fields)
    native = json.loads(pinned(HERE / "inventory.json",
                               "675d5688783798be1844237d461d3ada009f038dfdf2600d22ef2c1faf27da96"))
    local = json.loads(pinned(HERE / "downloaded-payloads.json",
                              "86ea24c0f7807783cb1fe2ded4e642425fc51d37f14a226c5a9a659dcc8dc641"))
    for sample in (native, local):
        require((sample["source"], sample["build"], sample["verification"]) ==
                (SOURCE, BUILD, PUBLICATION), "Inventory belongs to a different run")
    platforms = {}
    for entry in native["payloads"]:
        system = entry["platform"]
        observed = local["payloads"][system]
        require(observed["sha256"] == PACKAGES[observed["asset"]], "Installer digest mismatch")
        require(all(observed[key] == entry[key] for key in ("files", "digest")), "Inventory mismatch")
        check_paths(files[system], entry)
        platforms[system] = entry["files"]
    require(set(files) == set(platforms) == set(local["payloads"]) == {"linux", "macos", "windows"},
            "Missing inventory")
    return platforms


def installed():
    receipt = json.loads(pinned(HERE / "CHECKS.json", CHECKS), object_pairs_hook=unique_fields)
    check_receipt(receipt)
    cases = []
    interruptions = []
    for package in receipt["installers"].values():
        for worker in package["checks"].values():
            for observations in worker["rounds"]:
                cases.extend(observations)
            if "integrity" in worker:
                interruptions.extend(row["phase"] for row in worker["integrity"]["rows"])
    return {"passed": len(cases), "cancellations": sum(name.endswith(".cancel") for name in cases),
            "extra_interrupted_prefills": interruptions.count("prefill"),
            "extra_interrupted_decodes": interruptions.count("decode")}


def compare(before, current):
    require(before[:4] == current[:4] and before[5] == current[5], "Control or workload mismatch")
    controls = current[1:4]
    checks = [pair for row in controls for pair in row["checks"].values()]
    require(all(observed == reference for observed, reference in checks), "Fresh reference mismatch")
    result = {
        "release": SOURCE,
        "matched_predictions": sum(len(observed) for observed, _ in checks),
        "restart_hits": [hit for row in controls for hit in row["post_cancel_hits"]],
        "intentional_reuse": [row["prefix_tokens"] for row in controls],
        "phases": {},
    }
    for prior, now in zip(before[6:8], current[6:8], strict=True):
        previous = {row["name"]: row for row in prior["rows"]}
        items = {}
        for row in now["rows"]:
            old = previous[row["name"]]
            common = old["status"] == row["status"] == "complete"
            if common:
                require(all(old[k] == row[k] for k in ("ids", "output", "logits")),
                        "Different answer or fingerprint on " + row["name"])
            items[row["name"]] = {
                "earlier": old["status"], "current": row["status"],
                "current_correct": row["correct"], "matching_completion": True if common else None,
                "hits_earlier_and_current": [old.get("hit"), row.get("hit")],
            }
        summary = now["summary"]
        result["phases"][now["phase"]] = {
            "offers": items, "summary": summary, "first_step_ms": now["launches"][0]["ms"],
            "load_1m": now["host_load"][0],
        }
    return result


def main():
    prior_run, this_run = json.loads(pinned(
        HERE / "loader.json", "8b986a2533e434582cd5cadf670eb7fd2a5c23c9dcc1e9982b99e17a7c27a430"))
    require(this_run["source"] == SOURCE, "Unexpected source revision")
    earlier = ledger(HERE.parent / "mac/preview-mixed.jsonl", prior_run["ledger_sha256"])
    release = ledger(HERE / "mixed.jsonl", this_run["ledger_sha256"])
    result = compare(earlier, release)
    result["matching_inventory_files"] = inventories()
    result["installed_api_checks"] = installed()
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
