"""Build both native backends from immutable sources into the app directory."""
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import notices
else:
    import notices

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "runtime/lock.json").read_text())
PATCH = ROOT / "runtime/reflow.patch"
FALLBACK_PATCH = ROOT / "runtime/llama.patch"
BIN = ROOT / "reflow/bin"
SUFFIX = ".exe" if os.name == "nt" else ""


def run(*args, cwd=ROOT, **kwargs):
    subprocess.run([str(a) for a in args], cwd=cwd, check=True, **kwargs)


def hash_file(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def check_inputs(source, engine="magnitude"):
    for name, expected in LOCK[engine]["inputs"].items():
        if hash_file(source / name) != expected:
            raise ValueError(f"unexpected Magnitude input {name}")
    run("git", "apply", "--check", PATCH if engine == "magnitude" else FALLBACK_PATCH, cwd=source)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def checkout(name, path, offline):
    spec = LOCK[name]
    sha = spec["commit"]
    if not (path / ".git").exists():
        if offline:
            raise ValueError(f"missing {path} in offline build")
        path.mkdir(exist_ok=True, parents=True)
        run("git", "init", "-q", path)
        run("git", "-C", path, "config", "core.autocrlf", "false")
    if subprocess.run(["git", "-C", str(path), "cat-file", "-e", sha+"^{commit}"],
                      stderr=subprocess.DEVNULL).returncode:
        if offline:
            raise ValueError(f"missing pinned {name} commit")
        run("git", "-C", path, "fetch", "--no-tags", "--depth=1", spec["repository"], sha)
    if not git(path, "status", "--porcelain"):
        run("git", "-C", path, "checkout", "--detach", sha)
    if git(path, "rev-parse", "HEAD") != sha or git(path, "status", "--porcelain"):
        raise ValueError(f"refusing a modified source directory {path}")
    return path


def install(src, dest):
    temp = dest.with_name(dest.name + ".new")
    shutil.copy2(src, temp)
    os.replace(temp, dest)


def magnitude(source, args):
    check_inputs(source)
    dest = ROOT / "build/magnitude-target"
    cmd = ["cargo", "build", "--locked", "--release", "--package", "magnitude-engine-cli",
           "--bin", "magnitude-engine", "--target-dir", dest, "-j", args.jobs]
    if args.offline:
        cmd.append("--offline")
    exe = dest / "release" / ("magnitude-engine" + SUFFIX)
    if args.baseline:
        run(*cmd, cwd=source / "inference")
        install(exe, ROOT / "build" / ("stock-magnitude-engine" + SUFFIX))
    run("git", "apply", PATCH, cwd=source)
    try:
        if args.test:
            run("cargo", "test", "--locked", "-p", "magnitude-serving", "-p", "magnitude-scheduler",
                "--lib", "--target-dir", dest, "-j", args.jobs, *(["--offline"] if args.offline else []),
                cwd=source / "inference")
        notices.build(cmd, source / "inference", BIN / "magnitude-THIRD-PARTY.txt")
        install(exe, BIN / ("reflow-engine" + SUFFIX))
    finally:
        run("git", "apply", "--reverse", PATCH, cwd=source)
    check_inputs(source)


def llama(source, args):
    check_inputs(source, "llama")
    run("git", "apply", FALLBACK_PATCH, cwd=source)
    try:
        build_llama(source, args)
    finally:
        run("git", "apply", "--reverse", FALLBACK_PATCH, cwd=source)
    check_inputs(source, "llama")


def build_llama(source, args):
    build = ROOT / "build/llama-build"
    flags = ["-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF", "-DGGML_NATIVE=OFF",
             "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_SERVER=ON",
             "-DLLAMA_BUILD_TOOLS=ON", "-DLLAMA_BUILD_APP=OFF", "-DLLAMA_OPENSSL=OFF",
             "-DLLAMA_BUILD_UI=OFF", "-DLLAMA_USE_PREBUILT_UI=OFF", "-DLLAMA_CONNECT=OFF",
             "-DLLAMA_SUBPROCESS=OFF", "-DGGML_OPENMP=OFF",
             "-DGGML_CUDA=" + ("ON" if args.cuda else "OFF")]
    if platform.system() == "Darwin":
        flags += ["-DGGML_METAL=ON", "-DGGML_METAL_EMBED_LIBRARY=ON"]
    run("cmake", "-S", source, "-B", build, *flags)
    run("cmake", "--build", build, "--config", "Release", "--target", "llama-server", "-j", args.jobs)
    names = list((build / "bin").rglob("llama-server" + SUFFIX))
    if len(names) != 1:
        raise ValueError("expected one llama-server binary")
    install(names[0], BIN / names[0].name)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", choices=LOCK)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--baseline", action="store_true", help="also compile identical unpatched Magnitude")
    ap.add_argument("--cuda", action="store_true", help="compile optional llama.cpp CUDA support")
    ap.add_argument("--check-inputs", type=Path, help="verify a read-only local source selection")
    args = ap.parse_args()
    if args.check_inputs is not None:
        check_inputs(args.check_inputs.resolve(), args.only or "magnitude")
        return
    if args.jobs < 1:
        ap.error("choose a positive job count")
    BIN.mkdir(parents=True, exist_ok=True)
    for name in [args.only] if args.only else LOCK:
        source = checkout(name, ROOT / "build" / name, args.offline)
        (magnitude if name == "magnitude" else llama)(source, args)
        install(source / "LICENSE", BIN / (name + "-LICENSE.txt"))
        if (source / "NOTICE").is_file():
            install(source / "NOTICE", BIN / (name + "-NOTICE.txt"))
        output = BIN / (("reflow-engine" if name == "magnitude" else "llama-server") + SUFFIX)
        manifest = {"name": name, "commit": LOCK[name]["commit"], "binary": output.name,
                    "sha256": hash_file(output), "patch": hash_file(PATCH if name == "magnitude" else FALLBACK_PATCH)}
        (BIN / (name + ".json")).write_text(json.dumps(manifest, indent=2) + "\n")
        print(json.dumps(manifest))


if __name__ == "__main__":
    main()
