"""Exercise installed launch commands on disposable runners, using a verified local import."""
from __future__ import annotations

import configparser
import json
import os
from pathlib import Path
import plistlib
import runpy
import socket
import subprocess
import sys
import time

from reflow.client import status_at, strict_json
from reflow.models import CATALOG, digest, token
from reflow.protocols import require


# Use the Explorer shortcut from this install's temporary Start menu. The
# desktop starts a separate pythonw process. Only close this exact test app.
WINDOWS = r"""
$ErrorActionPreference = 'Stop'
$folder = Join-Path $env:LOCALAPPDATA 'Programs\Reflow'
$env:Path = $folder + ';' + $env:Path
if ((Get-Command reflow).Path -ne (Join-Path $folder 'reflow.cmd')) { throw 'unexpected path' }
$plan = reflow plan qwen35-08b --context 4096 --concurrency 1 | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $plan.name -ne 'qwen35-08b' -or $plan.workload.concurrency -ne 1) {
    throw 'installed PowerShell command failed'
}
$entry = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Reflow.cmd'
$script = Join-Path $folder 'start.py'
$env:REFLOW_HOME = $env:REFLOW_PROBE_HOME
$marker = Join-Path $env:REFLOW_HOME 'models\qwen35-08b'
if (Test-Path -LiteralPath $env:REFLOW_HOME) { throw 'expected an empty profile' }
& $entry
$end = [DateTime]::UtcNow.AddSeconds(60)
do {
    Start-Sleep -Milliseconds 250
    if (!(Test-Path -LiteralPath $marker -PathType Container)) { continue }
    $matchesForInstall = @(Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains($script) })
    if ($matchesForInstall.Count -ne 1) { continue }
    $window = Get-Process -Id $matchesForInstall[0].ProcessId
    if ($window.MainWindowTitle -eq 'Reflow' -and $window.MainWindowHandle -ne 0) {
        if (!$window.CloseMainWindow() -or !$window.WaitForExit(30000)) { throw 'window not closed' }
        exit 0
    }
} while ([DateTime]::UtcNow -lt $end)
throw 'no Reflow window for this install'
"""


def posix_entry(platform, app, desktop=Path("/usr/share/applications/reflow.desktop")):
    if platform=="darwin":
        contents=app.parent
        spec=plistlib.loads((contents/"Info.plist").read_bytes())
        require(spec["CFBundleIdentifier"]=="io.github.nazeeh111.reflow"
                and spec["CFBundleExecutable"]=="Reflow","wrong application entry")
        return [str(contents/"MacOS"/spec["CFBundleExecutable"])]
    require(platform=="linux","unexpected platform")
    data=configparser.ConfigParser(interpolation=None)
    data.read_string(desktop.read_text(encoding="utf-8"))
    entry=data["Desktop Entry"]
    require(entry["Type"]=="Application" and entry["Name"]=="Reflow"
            and entry["Exec"]=="/usr/bin/reflow desktop","unexpected desktop command")
    return entry["Exec"].split()


def launch(app, root):
    """Only the first scheduled Tk refresh creates a catalog model directory."""
    home=root/"launcher"
    require(not home.exists(),"stale launcher observation")
    if sys.platform=="win32":
        env=dict(os.environ,REFLOW_HOME=str(root/"shell"),REFLOW_PROBE_HOME=str(home))
        subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",WINDOWS],
                       env=env,stdin=subprocess.DEVNULL,timeout=135,check=True)
        cli=app/"reflow.cmd"
    else:
        cli=Path("/usr/local/bin/reflow" if sys.platform=="darwin" else "/usr/bin/reflow")
        proc=subprocess.Popen(posix_entry(sys.platform,app),stdin=subprocess.DEVNULL,
                              env=dict(os.environ,REFLOW_HOME=str(home)))
        try:
            end=time.monotonic()+60
            first=home/"models"/"qwen35-08b"
            while proc.poll() is None and not first.is_dir() and time.monotonic()<end:
                time.sleep(.1)
            require(first.is_dir() and proc.poll() is None,"desktop exit before scheduled plan")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=30)
    require((home/"models"/"qwen35-08b").is_dir() and not list(home.rglob("*.gguf")),
            "launcher did not request a pre-download plan")
    return cli


def closed(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1",port))!=0


def headless(cmd, home, worker, weights):
    """Start the installed CLI independently. Never print a credential or raw reply."""
    port=9527
    require(closed(port),"occupied desktop port")
    args=[str(cmd),"--home",str(home)]
    key=token(home)
    proc=subprocess.Popen([*args,"serve","checked","--context","1024","--port",str(port)],
                          stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        end=time.monotonic()+300
        while proc.poll() is None and time.monotonic()<end:
            try:
                before=status_at(port,key)
                break
            except (OSError, ValueError):
                time.sleep(.25)
        else:
            raise RuntimeError("installed server did not start")
        require(before["sha256"]==weights and before["worker_sha256"]==worker and before["device"]=="cpu"
                and before["model"]=="checked" and before["engine"]=="llama"
                and before["workload"]["context"]==1024 and before["workload"]["concurrency"]==1,
                "unexpected installed profile")
        response=subprocess.run([*args,"check","checked","--port",str(port)],timeout=700,
                                stdin=subprocess.DEVNULL,capture_output=True)
        report=strict_json(response.stdout)
        after=status_at(port,key)
        keys={(wire,kind) for wire in ("chat","messages","responses") for kind in ("text","schema","tools","cancel")}
        require(response.returncode==0 and report["stable"] and report["passed"] and report["mixed"]
                and report["worker"]==worker and report["sha256"]==weights
                and len(report["results"])==12 and keys=={(r["wire"],r["check"]) for r in report["results"] if r["passed"]}
                and after["session"]==before["session"]
                and after["counters"]["cancelled"]-before["counters"]["cancelled"]==3
                and after["counters"]["rejected"]==before["counters"]["rejected"],"import replay failed")
    finally:
        if proc.poll() is None:
            if sys.platform=="win32":
                subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],timeout=30,check=True,
                               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL)
            else:
                proc.terminate()
            proc.wait(timeout=30)
    require(closed(port),"server port still open")


def isolated():
    if sys.platform=="linux":
        test=runpy.run_path(str(Path(__file__).with_name("offline_codex.py")))["isolation"]
        require(os.geteuid()!=0 and test(),"expected non-root loopback namespace")
        return "loopback"
    return "local-file"


def main(app,home):
    import reflow
    stage="namespace"
    try:
        scope=isolated()
        require(Path(reflow.__file__).resolve().parent==app.resolve()/"reflow","unexpected package")
        manifest=strict_json((app/"reflow/bin/llama.json").read_bytes())
        worker=manifest["sha256"]
        weights=CATALOG["qwen3-06b"]["sha256"]
        require(digest(app/"reflow/bin"/manifest["binary"])==worker
                and digest(home/"models/checked/model.gguf")==weights,"unverified worker or import")
        stage="launcher"
        cli=launch(app,home.parent)
        print("::notice::Reflow desktop entry reached the first plan on",sys.platform,flush=True)
        stage="headless"
        headless(cli,home,worker,weights)
        stage="desktop"
        exercise=runpy.run_path(str(Path(__file__).with_name("desktop_live.py")))["exercise"]
        ui=exercise(app,home)
        require(scope==isolated() and closed(9527),"incomplete cleanup or isolation")
        print("DESKTOP_LIVE",json.dumps(ui,sort_keys=True,allow_nan=False),flush=True)
        print("Installed entry",sys.platform,scope,worker,"12 3 closed",flush=True)
        print("::notice::Reflow imported CLI and desktop passed on",sys.platform,scope,flush=True)
    except Exception as exc:
        print("::error::Reflow installed",sys.platform,stage,type(exc).__name__,flush=True)
        raise


if __name__=="__main__":
    main(Path(sys.argv[1]),Path(sys.argv[2]))
