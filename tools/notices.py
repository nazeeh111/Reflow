"""Collect redistribution notices from the crates actually built by Cargo."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import tomllib


def collect(cargo_messages, lock):
    registry = {(x["name"], x["version"]): x["checksum"] for x in lock["package"]
                if x.get("source", "").startswith("registry+")}
    used = {}
    for line in cargo_messages:
        if not line.startswith("{"):
            continue
        item = json.loads(line)
        if item.get("reason") != "compiler-artifact":
            continue
        source = item["package_id"]
        if source.startswith("path+"):
            continue
        if not source.startswith("registry+"):
            raise ValueError("expected only Cargo.lock registry and pinned workspace artifacts")
        path = Path(item["manifest_path"])
        spec = tomllib.loads(path.read_text("utf-8"))["package"]
        key = (spec["name"], spec["version"])
        if key not in registry:
            raise ValueError("missing registry package identity")
        if key in used:
            continue
        root = path.parent.resolve()
        sources = list(root.iterdir())
        if spec.get("license-file"):
            sources.append(root / spec["license-file"])
        candidates = []
        for child in sources:
            if not child.name.lower().startswith(("license", "licence", "notice", "copying", "copyright")):
                continue
            if child.is_dir():
                candidates.extend(f for f in child.iterdir() if f.is_file())
            else:
                candidates.append(child)
        licenses = []
        for f in sorted(set(candidates)):
            if not f.is_file() or not f.resolve().is_relative_to(root) or f.stat().st_size > (2 << 20):
                raise ValueError("unexpected license file")
            text = f.read_text("utf-8", errors="replace").strip()
            if "\x00" in text:
                raise ValueError("binary file in license directory")
            if text:
                licenses.append((str(f.relative_to(root).as_posix()), text))
        identifier = spec.get("license") or "see package license file"
        if not licenses and not spec.get("license"):
            raise ValueError("no license identified for " + key[0])
        used[key] = (registry[key], identifier, licenses)
    if not used:
        raise ValueError("missing dependency inventory")
    return used


def write(used, output):
    body = ["Magnitude engine dependency inventory", "",
            "Includes build dependencies and their published license texts where supplied.",
            "Package sources are identified by their crates.io name, version and Cargo.lock checksum.",
            "A crate may offer a choice of licenses. Each upstream notice is retained.", ""]
    texts = {}
    missing = []
    families = set()
    for (name, version), (digest, license, notices) in sorted(used.items()):
        families.add(license)
        body.extend([f"{name} {version}   {license}", f"https://crates.io/crates/{name}/{version}   {digest}"])
        for filename, content in notices:
            uid = hashlib.sha256(content.encode()).hexdigest()
            texts.setdefault(uid, content)
            body.append(f"  {filename}   {uid}")
        if not notices:
            missing.append(f"{name} {version} {license}")
        body.append("")
    for uid, content in sorted(texts.items()):
        body.extend([f"License text {uid}", "", content, ""])
    output.write_bytes("\n".join(body).encode())
    print("Compiled registry dependency count", len(used))
    print("Dependency licenses", sorted(families))
    print("License identifiers without a separate text file", missing)


def build(cmd, directory, target):
    with subprocess.Popen([str(x) for x in [*cmd, "--message-format=json-render-diagnostics"]],
                          cwd=directory, stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
        messages = list(proc.stdout)
        if code := proc.wait():
            raise subprocess.CalledProcessError(code, cmd)
    lock = tomllib.loads((directory / "Cargo.lock").read_text("utf-8"))
    write(collect(messages, lock), target)
