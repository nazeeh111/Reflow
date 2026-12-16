"""Check one downloaded installer or the complete seven-file Reflow preview offline.

The fixed SHA-256 digests identify the tested files. They do not certify a publisher.
Run with Python 3.11 or newer. This program reads files and executes no installer.
"""
import argparse
import hashlib
import json
from pathlib import Path

SOURCE = "55a51542f4322389948d91d565a8b9888f413af9"
BUILD = 49765854240
PACKAGES = {
    "Reflow-0.1.0-native-linux-amd64.deb":
        "536b5be20236a1a5fd7527e69fcf3d6e64f1f9310c5ca9e310a6d4f7de66185e",
    "Reflow-0.1.0-native-macos.pkg":
        "798f1d80aa905dbbabb7842440534ab94c55c4d80bf2e6047d2cdef2f70b8189",
    "Reflow-0.1.0-native-windows.zip":
        "a39e64225253a74ef5a937c2078fe2c4736e1cf252f14ac3022def466d5f59b8",
}
RESULTS = "d0ae9bd9e237a0b1e31a1c086e2ccbf89c60415fbca66e9e33c19fdd70539faf"
PUBLICATION = 49800536061
CHECKS = "1a96007c2fea77a50a1152614f350968f25e4a57369aa903a7ef4b42ace38131"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_file(path, expected):
    require(not path.is_symlink() and path.is_file(), "Missing or linked file " + path.name)
    receipt = None
    with path.open("rb") as stream:
        if path.name == "CHECKS.json":
            receipt = stream.read(65537)
            require(len(receipt) <= 65536, "Oversized installation record")
            actual = hashlib.sha256(receipt).hexdigest()
        else:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == expected, "SHA-256 mismatch for " + path.name)
    return receipt


def verify(path):
    require(not path.is_symlink(), "Choose an installer or directory directly")
    if not path.is_dir():
        require(path.name in PACKAGES, "Select a Reflow 0.1.0 installer with its original filename")
        check_file(path, PACKAGES[path.name])
        return [path.name]
    require(PUBLICATION is not None and CHECKS is not None, "The report lacks a published verification identity")
    sha = {**PACKAGES, "CHECKS.json": CHECKS, "RESULTS.html": RESULTS,
           "SOURCE.txt": hashlib.sha256((SOURCE + "\n").encode()).hexdigest()}
    listing = "".join(f"{sha[f]}  {f}\n" for f in sorted(sha)).encode()
    sha["SHA256SUMS"] = hashlib.sha256(listing).hexdigest()
    receipt = check_file(path / "CHECKS.json", CHECKS)
    for name, expected in sha.items():
        if name != "CHECKS.json":
            check_file(path / name, expected)
    check_receipt(json.loads(receipt))
    return sorted(sha)


def check_receipt(checks):
    require((checks["source"], checks["build"], checks["verification_run"]) ==
            (SOURCE, BUILD, PUBLICATION), "The receipt belongs to another verification")
    require(set(checks["installers"]) == set(PACKAGES), "Missing or extra installer receipt")
    cases = {f"{api}.{case}" for api in ("chat", "responses", "messages")
             for case in ("text", "schema", "tools", "cancel")}
    for name, record in checks["installers"].items():
        require(record["sha256"] == PACKAGES[name], "Stale installer " + name)
        require(set(record["checks"]) == {
            "qwen3-06b/llama", "qwen35-08b/magnitude", "qwen35-08b/llama"
        }, "Incomplete worker matrix")
        for config in record["checks"].values():
            require((config["context"], config["concurrency"], config["prefill"]) == (4096, 1, 256),
                    "Worker configuration changed")
            require(len(config["rounds"]) == 3, "Expected three rounds")
            for observations in config["rounds"]:
                require(set(observations) == cases and set(observations.values()) == {"pass"},
                        "Missing or failed API case")
        guard = record["checks"]["qwen35-08b/magnitude"]["integrity"]
        require([r["phase"] for r in guard["rows"]] == ["prefill", "decode"] * 3,
                "Missing interruption control")
        require(all(r["result"] == guard["reference"] and r["cancellations"] == 1
                    for r in guard["rows"]), "Incorrect result after an interruption")
        for row in guard["rows"]:
            observed = row["observed"]
            if row["phase"] == "prefill":
                require(0 < observed["prefill"] < observed["prompt"], "Missing partial prefill")
            else:
                require(observed["visible_chunks"] >= 1, "Missing decode observation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="one installer or the directory with all seven files")
    try:
        names = verify(parser.parse_args().path)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise SystemExit(str(error))
    print("Verified at " + SOURCE)
    for name in names:
        print("OK  " + name)
