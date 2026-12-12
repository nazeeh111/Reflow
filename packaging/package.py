"""Build auditable desktop installers, with or without the pinned binaries."""
import argparse
import gzip
import hashlib
import io
import json
import os
import plistlib
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from windows import MARKER, files

BASE = Path(__file__).resolve().parents[1]
VERSION = "0.1.0"
DIST = BASE / "dist"
PRODUCT = "Reflow"
DESKTOP = """[Desktop Entry]
Name=Reflow
Comment=Check memory fit and run a local agent server
Exec=/usr/bin/reflow desktop
Icon=reflow
Type=Application
Terminal=false
Categories=Development;Utility;
"""
MARK = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" rx="13" fill="#f2f4f7"/>
<path d="M9 13h39v9H9zm0 15h17v9H9z" fill="#141414"/>
<path d="M31 28h24v9H31zm0 15h15v9H31z" fill="#1d5fbf"/>
</svg>
"""


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    path.chmod(mode)


def app(root, native):
    root.mkdir(parents=True, exist_ok=True)
    for p in sorted((BASE / "reflow").glob("*.py")):
        write(root / "reflow" / p.name, p.read_bytes())
    for name in ("LICENSE", "NOTICE", "README.md", "SECURITY.md"):
        write(root / name, (BASE / name).read_bytes())
    write(root / "start.py", (BASE / "packaging/start.py").read_bytes())
    write(root / "versions.json", (BASE / "runtime/lock.json").read_bytes())
    for pattern in ("docs/*.md", "runtime/*.md", "runtime/*.patch", "runtime/licenses/*.txt", "research/*.md"):
        for file in sorted(BASE.glob(pattern)):
            write(root / file.relative_to(BASE), file.read_bytes())
    write(root / "runtime/lock.json", (BASE / "runtime/lock.json").read_bytes())
    if native:
        versions = json.loads((BASE / "runtime/lock.json").read_text())
        for name in ("magnitude", "llama"):
            folder = BASE / "reflow/bin"
            manifest = folder / (name + ".json")
            metadata = json.loads(manifest.read_text())
            expected = ("reflow-engine" if name == "magnitude" else "llama-server")
            if sys.platform == "win32":
                expected += ".exe"
            binary = folder / expected
            if metadata["binary"] != expected or metadata["commit"] != versions[name]["commit"]:
                raise ValueError("worker source mismatch")
            with binary.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != metadata["sha256"]:
                    raise ValueError("worker digest mismatch")
            patch = BASE / "runtime" / ("reflow.patch" if name == "magnitude" else "llama.patch")
            if metadata["patch"] != hashlib.sha256(patch.read_bytes()).hexdigest():
                raise ValueError("worker patch mismatch")
            dest = root / "reflow/bin"
            dest.mkdir(exist_ok=True)
            shutil.copy2(binary, dest / binary.name)
            if name == "magnitude":
                shutil.copy2(folder / "magnitude-THIRD-PARTY.txt", dest)
            for extra in (manifest, folder / (name + "-LICENSE.txt"), folder / (name + "-NOTICE.txt")):
                if extra.name.endswith("-NOTICE.txt") and not extra.exists():
                    continue
                shutil.copy2(extra, dest / extra.name)


def archive(tree, path):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as output:
        for item in sorted(tree.rglob("*")):
            if item.is_file():
                info = zipfile.ZipInfo(item.relative_to(tree).as_posix(), (2026, 1, 1, 0, 0, 0))
                info.external_attr = item.stat().st_mode << 16
                info.create_system = 3
                info.compress_type = zipfile.ZIP_DEFLATED
                with output.open(info, "w") as zipped, item.open("rb") as source:
                    shutil.copyfileobj(source, zipped)
    with zipfile.ZipFile(path) as check:
        if check.testzip() is not None:
            raise ValueError("zip integrity failure")


def windows(root, native, label):
    app(root / "app", native)
    write(root / "app/reflow.cmd", '@echo off\r\npy -3 -I -B "%~dp0start.py" %*\r\n')
    write(root / "app/Desktop.cmd", '@echo off\r\nstart "" pyw -3 -I -B "%~dp0start.py" desktop\r\n')
    write(root / "app" / MARKER, json.dumps(files(root / "app"), sort_keys=True))
    write(root / "setup.py", (BASE / "packaging/windows.py").read_bytes())
    for name, flag in (("Install", ""), ("Uninstall", "--remove")):
        write(root / (name + ".cmd"), '@echo off\r\npy -3 -I -B "%~dp0setup.py" ' + flag +
              '\r\nif errorlevel 1 (pause & exit /b 1)\r\n')
    archive(root, DIST / f"Reflow-{label}-windows.zip")


def mac(root, native, label):
    bundle = root / "Applications/Reflow.app/Contents"
    app(bundle / "Resources", native)
    write(bundle / "Info.plist", plistlib.dumps(dict(
        CFBundleIdentifier="io.github.nazeeh111.reflow", CFBundleExecutable="Reflow",
        CFBundleName=PRODUCT, CFBundleDisplayName=PRODUCT, CFBundlePackageType="APPL",
        CFBundleVersion=VERSION, CFBundleShortVersionString=VERSION, NSHighResolutionCapable=True)))
    common = """#!/bin/sh
set -eu
for py in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if [ -x "$py" ] && "$py" -I -B -c 'import sys; sys.exit(sys.version_info<(3,11))' 2>/dev/null; then
        exec "$py" -I -B "$app/start.py" "$@"
    fi
done
echo 'Reflow needs Python 3.11 or later.' >&2
exit 1
"""
    write(bundle / "MacOS/Reflow", common.replace("set -eu", 'set -eu\napp="$(dirname "$0")/../Resources"\nset -- desktop'), 0o755)
    write(root / "usr/local/bin/reflow",
          common.replace("set -eu", "set -eu\napp=/Applications/Reflow.app/Contents/Resources"), 0o755)
    if shutil.which("pkgbuild"):
        subprocess.run(["pkgbuild", "--root", str(root), "--identifier", "io.github.nazeeh111.reflow",
                        "--version", VERSION, "--install-location", "/", "--ownership", "recommended",
                        str(DIST / f"Reflow-{label}-macos.pkg")], check=True)
    else:
        archive(root, DIST / f"Reflow-{label}-macos.zip")


def tgz(folder):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for member in sorted(folder.rglob("*")):
            info = tar.gettarinfo(str(member), "./" + member.relative_to(folder).as_posix())
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = "root"
            if member.is_file():
                with member.open("rb") as f:
                    tar.addfile(info, f)
            else:
                info.mode = 0o755
                tar.addfile(info)
    return gzip.compress(buf.getvalue(), mtime=0)


def linux(root, native, label):
    arch = "all"
    if native:
        import platform
        arch = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
    data = root / "data"
    app(data / "usr/lib/reflow", native)
    write(data / "usr/bin/reflow", '#!/bin/sh\nexec /usr/bin/python3 -I -B /usr/lib/reflow/start.py "$@"\n', 0o755)
    write(data / "usr/share/applications/reflow.desktop", DESKTOP)
    write(data / "usr/share/icons/hicolor/scalable/apps/reflow.svg", MARK)
    write(data / "usr/share/doc/reflow-local/copyright", (BASE / "LICENSE").read_bytes())
    write(root / "meta/control", f"""Package: reflow-local
Version: {VERSION}
Section: utils
Priority: optional
Architecture: {arch}
Maintainer: Reflow contributors <196516325+nazeeh111@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-tk
Description: Local model planning and an authenticated agent gateway
 Reflow provides a desktop, CLI, and offline inference service.
""")
    path = DIST / f"Reflow-{label}-linux-{arch}.deb"
    with path.open("wb") as out:
        out.write(b"!<arch>\n")
        for name, blob in (("debian-binary", b"2.0\n"), ("control.tar.gz", tgz(root / "meta")),
                           ("data.tar.gz", tgz(data))):
            header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(blob):<10}" + chr(96) + "\n"
            if len(header) != 60:
                raise ValueError("invalid ar header")
            out.write(header.encode() + blob + (b"\n" if len(blob) % 2 else b""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-workers", action="store_true", help="include both built workers for this OS")
    parser.add_argument("--target", choices=["windows", "macos", "linux", "all"], default="all")
    parser.add_argument("--keep-stage", action="store_true", help="retain staging trees under build/ for inspection")
    args = parser.parse_args()
    host = {"win32": "windows", "darwin": "macos", "linux": "linux"}[sys.platform]
    if args.with_workers and args.target != host:
        parser.error("choose the host target for a native build")
    dist_label = VERSION + ("-native" if args.with_workers else "-client")
    DIST.mkdir(exist_ok=True)
    for target, builder in (("windows", windows), ("linux", linux), ("macos", mac)):
        if args.target in (target, "all"):
            stage = BASE / "build/stage"
            stage.mkdir(parents=True, exist_ok=True)
            root = Path(tempfile.mkdtemp(dir=stage, prefix=target + "-"))
            try:
                builder(root, args.with_workers, dist_label)
            finally:
                if not args.keep_stage:
                    shutil.rmtree(root)
                else:
                    print("Inspect", root)
    output = []
    for path in sorted(DIST.glob(f"Reflow-{dist_label}-*")):
        if path.suffix in (".pkg", ".zip", ".deb"):
            with path.open("rb") as f:
                output.append(hashlib.file_digest(f, "sha256").hexdigest() + "  " + path.name)
    write(DIST / "SHA256SUMS", "\n".join(output) + "\n")
    print("\n".join(output))


if __name__ == "__main__":
    main()
