"""Build the isolated no-exporter control. Never install or package this binary."""
import argparse
import json
import subprocess

from tools.build import ROOT, check_inputs, checkout, git, hash_file, install, run

ENTRY = "inference/engine/cli/src/main.rs"
PROVIDER = b"    let _telemetry = Telemetry::open(&options.telemetry_endpoint);\n"


def without_exporter(raw):
    if raw.count(PROVIDER) != 1:
        raise ValueError("changed provider setup")
    return raw.replace(PROVIDER, b"", 1)


def build(jobs):
    source = checkout("magnitude", ROOT / "build/magnitude", offline=True)
    check_inputs(source)
    main = source / ENTRY
    raw = main.read_bytes()
    controlled = without_exporter(raw)
    target = ROOT / "build/magnitude-target"
    stock = ROOT / "build/stock-magnitude-engine"
    candidate = ROOT / "reflow/bin/reflow-engine"
    quiet = ROOT / "build/quiet-magnitude-engine"
    if not stock.is_file() or not candidate.is_file() or quiet.exists():
        raise ValueError("build both pinned engines in a clean checkout first")
    metadata = dict(commit=git(source, "rev-parse", "HEAD"), original=hash_file(main),
                    rustc=subprocess.check_output(["rustc","--version"],cwd=source/"inference",text=True).strip())
    main.write_bytes(controlled)
    try:
        metadata["modified"] = hash_file(main)
        run("cargo","build","--offline","--locked","--release","--package","magnitude-engine-cli",
            "--bin","magnitude-engine","--target-dir",target,"-j",jobs,cwd=source / "inference")
        install(target / "release/magnitude-engine",quiet)
    finally:
        if main.read_bytes() != controlled:
            raise RuntimeError("unexpected source edit, preserving working copy")
        main.write_bytes(raw)
    check_inputs(source)
    if git(source,"status","--porcelain"):
        raise RuntimeError("unrestored source tree")
    metadata["binaries"] = list(map(hash_file, (stock,quiet,candidate)))
    if len(set(metadata["binaries"])) != 3:
        raise ValueError("three distinct executables required")
    (ROOT/"build/control.json").write_text(json.dumps(metadata)+"\n")
    print(json.dumps(metadata))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--jobs",type=int,default=3)
    build(p.parse_args().jobs)
