"""Check sealed package contents without installation or modifying a user profile."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from windows import files, linked, MARKER

BASE = Path(__file__).resolve().parents[1]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def content(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(root, platform, native):
    """Account for every regular file in the installable tree before running it."""
    prefix, wrappers = {
        "linux": ("usr/lib/reflow/", {"usr/bin/reflow","usr/share/applications/reflow.desktop",
                  "usr/share/icons/hicolor/scalable/apps/reflow.svg","usr/share/doc/reflow-local/copyright"}),
        "windows": ("app/", {"Install.cmd","Uninstall.cmd","setup.py","app/reflow.cmd","app/Desktop.cmd",
                    "app/"+MARKER}),
        "macos": ("Applications/Reflow.app/Contents/Resources/",
                  {"Applications/Reflow.app/Contents/Info.plist","Applications/Reflow.app/Contents/MacOS/Reflow",
                   "usr/local/bin/reflow"}),
    }[platform]
    sources={prefix+f:BASE/f for f in ("LICENSE","NOTICE","README.md","SECURITY.md","runtime/lock.json")}
    sources[prefix+"versions.json"]=BASE/"runtime/lock.json"
    sources[prefix+"start.py"]=BASE/"packaging/start.py"
    for pattern in ("reflow/*.py","docs/*.md","runtime/*.md","runtime/*.patch","runtime/licenses/*.txt","research/*.md"):
        for path in BASE.glob(pattern):
            check(path.is_file() and not path.is_symlink(),"invalid release source")
            sources[prefix+path.relative_to(BASE).as_posix()]=path
    if platform=="windows":
        sources["setup.py"]=BASE/"packaging/windows.py"
    if platform=="linux":
        sources["usr/share/doc/reflow-local/copyright"]=BASE/"LICENSE"
    expected=set(sources)|wrappers
    if native:
        folder=prefix+"reflow/bin/"
        expected.add(folder+"magnitude-THIRD-PARTY.txt")
        for name,binary in (("magnitude","reflow-engine"),("llama","llama-server")):
            exe=binary+(".exe" if platform=="windows" else "")
            metadata=folder+name+".json"
            expected.update([metadata,folder+exe,folder+name+"-LICENSE.txt"])
            notice=folder+name+"-NOTICE.txt"
            if (root/notice).is_file():
                expected.add(notice)
            manifest=json.loads((root/metadata).read_bytes())
            check(manifest["binary"]==exe,"unexpected worker name")
            check(manifest["commit"]==json.loads((BASE/"runtime/lock.json").read_bytes())[name]["commit"]
                  and manifest["patch"]==content(BASE/"runtime"/("reflow.patch" if name=="magnitude" else "llama.patch")),
                  "worker source mismatch")
    found={}
    for path in root.rglob("*"):
        check(not linked(path),"unexpected link in install tree")
        if path.is_dir():
            continue
        name=path.relative_to(root).as_posix()
        check(path.is_file() and name in expected,"unexpected file in install tree")
        found[name]=content(path)
    check(set(found)==expected,"missing file in install tree")
    check(all(found[k]==content(v) for k,v in sources.items()),"packaged source differs")
    record=json.dumps(found,sort_keys=True,separators=(",",":")).encode("ascii")
    stamp=hashlib.sha256(record).hexdigest()
    print("Package inventory",platform,len(found),stamp,flush=True)
    return found


def archive_members(z):
    names=z.namelist()
    check(len(names)==len(set(names)) and len(names)==len({n.casefold() for n in names}),
          "duplicate package member")
    check(all(not Path(n).is_absolute() and ".." not in Path(n).parts and chr(92) not in n for n in names),
          "unexpected archive path")
    check(z.testzip() is None,"zip CRC mismatch")


def verify_app(app, test_dir, *, native=False):
    for code in (BASE / "reflow").glob("*.py"):
        check(content(code) == content(app / "reflow" / code.name), f"{code.name} differs")
    check(content(app / "start.py") == content(BASE / "packaging/start.py"), "launcher mismatch")
    for name in ("LICENSE", "SECURITY.md", "NOTICE", "README.md"):
        check(content(app / name) == content(BASE / name), f"{name} mismatch")
    for src in (BASE / "runtime/licenses").glob("*.txt"):
        check(content(app / "runtime/licenses" / src.name) == content(src), "missing component license")
    check((app / "reflow/bin").is_dir() == native, "unexpected package type")
    if native:
        binary_root = app / "reflow/bin"
        check((binary_root / "magnitude-THIRD-PARTY.txt").stat().st_size > 1000, "incomplete attributions")
        for engine, flag in (("magnitude", "--help"), ("llama", "--version")):
            manifest = json.loads((binary_root / (engine + ".json")).read_bytes())
            binary = binary_root / manifest["binary"]
            check(binary.parent == binary_root and binary.is_file(), "worker path mismatch")
            check(content(binary) == manifest["sha256"], "sealed worker mismatch")
            check((binary_root / (engine + "-LICENSE.txt")).is_file(), "upstream license missing")
            subprocess.run([str(binary), flag], check=True, capture_output=True, timeout=30, cwd=test_dir)
        print("  extracted native executables verified")
    check(not any(p.name.startswith(".env") or p.suffix in {".gguf", ".key", ".pem", ".part"}
                  for p in app.rglob("*")), "private file in package")
    result = subprocess.run([sys.executable, "-I", "-B", str(app / "start.py"),
                             "--home", str(test_dir / "profile"), "plan", "qwen3-06b",
                             "--concurrency", "4", "--ram-mib", "8192"], check=True,
                            capture_output=True, text=True, cwd=test_dir)
    estimate = json.loads(result.stdout)
    check(estimate["kv"] == 1879048192 and estimate["fit"] == "likely", "unexpected packaged fit")
    result = subprocess.run([sys.executable,"-I","-B",str(app/"start.py"),"--home",str(test_dir/"profile"),
                             "compare","--ram-mib","16384"],check=True,capture_output=True,
                            text=True,cwd=test_dir,env={k:v for k,v in os.environ.items() if k!="REFLOW_BIN"})
    comparison=json.loads(result.stdout)
    row=next(r for r in comparison["models"] if r["name"]=="qwen35-4b")
    if native:
        local=json.loads((app/"reflow/bin/magnitude.json").read_bytes())["sha256"]
        matches=local==row["agent_observation"]["observed_worker_sha256"]
        check(row["worker_sha256"]==local and
              comparison["worker_check"]==("matched" if matches else "different") and
              comparison["codex_candidate"]==("qwen35-4b" if matches else None),
              "worker and recommendation disagree")
    else:
        check(comparison["worker_check"]=="not-installed" and row["worker_sha256"] is None,
              "pre-installation advice is not labeled")
    print("  packaged recommendation verified",comparison["worker_check"])
    help_text = subprocess.run([sys.executable, "-I", "-B", str(app / "start.py"), "check", "--help"],
                               check=True, capture_output=True, text=True, cwd=test_dir)
    check("reflow check" in help_text.stdout, "installed API check unavailable")
    print("  packaged CLI plan passed on", sys.platform, flush=True)


def ar_files(blob):
    stream = io.BytesIO(blob)
    check(stream.read(8) == b"!<arch>\n", "bad ar magic")
    while head := stream.read(60):
        check(len(head) == 60 and head.endswith(b"\x60\n"), "bad ar header")
        count = int(head[48:58])
        name = head[:16].strip().rstrip(b"/").decode()
        data = stream.read(count)
        check(len(data) == count, "truncated archive")
        if count % 2:
            check(stream.read(1) == b"\n", "bad padding")
        yield name, data


def linux(pkg, target):
    members = list(ar_files(pkg.read_bytes()))
    check(len(members)==3, "unexpected deb members")
    parts = dict(members)
    check(list(parts) == ["debian-binary", "control.tar.gz", "data.tar.gz"]
          and parts["debian-binary"] == b"2.0\n", "bad deb structure")
    for section in ("control", "data"):
        with tarfile.open(fileobj=io.BytesIO(parts[section+".tar.gz"]), mode="r:gz") as f:
            paths=set()
            for m in f:
                check(m.name not in paths,"duplicate package member")
                paths.add(m.name)
                check(m.uid == m.gid == 0 and (m.isfile() or m.isdir()), "unexpected package member")
            f.extractall(target / section, filter="data")
    check("Package: reflow-local" in (target / "control/control").read_text(), "missing package name")
    check({p.relative_to(target/"control").as_posix() for p in (target/"control").rglob("*")}=={"control"},
          "unexpected Debian control file")
    inventory(target/"data","linux","-native-" in pkg.name)
    root = target / "data/usr"
    check("Exec=/usr/bin/reflow desktop" in (root / "share/applications/reflow.desktop").read_text(),
          "desktop entry mismatch")
    check((root / "bin/reflow").stat().st_mode & 0o111, "missing CLI executable bit")
    verify_app(root / "lib/reflow", target, native="-native-" in pkg.name)


def windows(pkg, target):
    with zipfile.ZipFile(pkg) as z:
        archive_members(z)
        z.extractall(target)
    inventory(target,"windows","-native-" in pkg.name)
    for name in ("Install.cmd", "Uninstall.cmd", "setup.py", "app/Desktop.cmd", "app/reflow.cmd"):
        check((target / name).is_file(), f"missing {name}")
    check(files(target / "app") == json.loads((target / "app" / MARKER).read_text()), "payload drift")
    verify_app(target / "app", target, native="-native-" in pkg.name)


def mac(pkg, target):
    if pkg.suffix == ".pkg":
        subprocess.run(["pkgutil", "--expand-full", str(pkg), str(target / "pkg")], check=True)
    else:
        with zipfile.ZipFile(pkg) as z:
            archive_members(z)
            z.extractall(target)
    bundles = list(target.rglob("Reflow.app"))
    check(len(bundles) == 1, "expected one app")
    inventory(bundles[0].parents[1],"macos","-native-" in pkg.name)
    bundle = bundles[0] / "Contents"
    info = plistlib.loads((bundle / "Info.plist").read_bytes())
    command = bundle / "MacOS" / info["CFBundleExecutable"]
    check(command.is_file(), "missing desktop launcher")
    if pkg.suffix == ".pkg":
        check(command.stat().st_mode & 0o111, "desktop launcher not executable")
        subprocess.run(["/bin/sh", "-n", str(command)], check=True)
        subprocess.run(["/bin/sh", "-n", str(bundles[0].parents[1] / "usr/local/bin/reflow")], check=True)
    verify_app(bundle / "Resources", target, native="-native-" in pkg.name)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dist", type=Path, default=BASE / "dist")
    p.add_argument("--keep-stage", action="store_true")
    args = p.parse_args()
    root = BASE / "build/checked"
    root.mkdir(exist_ok=True, parents=True)
    failed = []
    lines = (args.dist / "SHA256SUMS").read_text().splitlines()
    check(lines, "no artifacts")
    for line in lines:
        digest, name = line.split("  ", 1)
        check(Path(name).name == name, "unexpected filename")
        path = args.dist / name
        print(name, flush=True)
        dest = Path(tempfile.mkdtemp(dir=root))
        try:
            check(content(path) == digest, "checksum mismatch")
            if "-windows." in name:
                windows(path, dest)
            elif "-macos." in name:
                mac(path, dest)
            elif "-linux-" in name:
                linux(path, dest)
            else:
                raise ValueError("unrecognized platform")
        except Exception as e:
            failed.append((name, str(e)))
        finally:
            if not args.keep_stage:
                shutil.rmtree(dest)
    if failed:
        raise SystemExit(str(failed))


if __name__ == "__main__":
    main()
