"""Per-user, reversible setup. No elevation and no PATH edits."""
import hashlib
import json
import os
import shutil
import stat
import sys
from pathlib import Path

MARKER = "Reflow-install.json"


def linked(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISLNK(info.st_mode) or bool(getattr(info,"st_file_attributes",0) & 0x400)
            or stat.S_ISREG(info.st_mode) and info.st_nlink != 1)


def files(tree):
    # Validate each directory before enumerating it. A junction must never
    # bring other user data into an installation, upgrade or uninstall.
    output = {}
    pending = [tree]
    while pending:
        current = pending.pop()
        if linked(current):
            raise ValueError("links are not accepted in this installer")
        if current.is_dir():
            pending.extend(current.iterdir())
        elif not current.is_file():
            raise ValueError("unexpected installer entry")
        elif current != tree / MARKER:
            with current.open("rb") as f:
                output[current.relative_to(tree).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
    return output


def setup(source, programs, shortcuts, remove=False):
    dest = programs / "Reflow"
    entry = shortcuts / "Reflow.cmd"
    launcher = b'@echo off\r\ncall "%LOCALAPPDATA%\\Programs\\Reflow\\Desktop.cmd"\r\n'
    manifest = dest / MARKER
    if any(linked(p) for p in (source,dest,entry,manifest)):
        raise ValueError("refusing a linked installation")
    old = dest.with_name("Reflow.rollback")
    stage = dest.with_name("Reflow.installing")
    if stage.exists() or old.exists():
        raise ValueError("review the interrupted installation before retrying")
    if entry.exists() and entry.read_bytes() != launcher:
        raise ValueError("an unrelated shortcut already exists")
    if dest.exists():
        if not manifest.is_file() or files(dest) != json.loads(manifest.read_text()):
            raise ValueError("local changes detected, keeping the installation intact")
    elif remove:
        raise ValueError("Reflow is not installed")
    elif entry.exists():
        raise ValueError("shortcut exists without a managed installation")
    if remove:
        dest.rename(old)
        try:
            entry.unlink(missing_ok=True)
        except Exception:
            old.rename(dest)
            raise
        shutil.rmtree(old)
        return
    if files(source) != json.loads((source / MARKER).read_text()):
        raise ValueError("payload integrity check failed")
    programs.mkdir(exist_ok=True, parents=True)
    shortcuts.mkdir(exist_ok=True, parents=True)
    shutil.copytree(source, stage)
    if files(stage) != json.loads((source / MARKER).read_text()):
        raise ValueError("copy verification failed")
    if dest.is_dir():
        dest.rename(old)
    try:
        stage.rename(dest)
        if not entry.exists():
            with entry.open("xb") as f:
                f.write(launcher)
    except Exception:
        if dest.exists():
            dest.rename(stage)
        if old.exists():
            old.rename(dest)
        raise
    if old.exists():
        shutil.rmtree(old)


if __name__ == "__main__":
    if sys.version_info < (3, 11) or os.name != "nt":
        sys.exit("Windows with Python 3.11+ is required.")
    import tkinter
    setup(Path(__file__).resolve().parent / "app", Path(os.environ["LOCALAPPDATA"]) / "Programs",
          Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs",
          sys.argv[1:] == ["--remove"])
    print("Completed. Models and agent data in your user profile were left intact.")
