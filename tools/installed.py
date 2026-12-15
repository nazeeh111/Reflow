"""Exercise a native package on its own OS in an ephemeral CI account."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile

from reflow import __version__
from reflow.client import status_at
from reflow.models import CATALOG, digest
from reflow.plan import MAC_MARGIN_REASON, available_ram
from research.conformance import replay
from research.direct_integrity import check_completion, interrupt, request_body
from tools.live import get
from tools.release import receipt


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def run(argv, **kwargs):
    return subprocess.run([str(x) for x in argv], check=True, stdin=subprocess.DEVNULL, timeout=240, **kwargs)


def windows(pkg, directory, env):
    dest = directory / "unpacked"
    with zipfile.ZipFile(pkg) as f:
        require(all(not Path(path).is_absolute() and ".." not in Path(path).parts for path in f.namelist()),
                "unexpected archive member")
        f.extractall(dest)
    env.update(APPDATA=str(directory / "roaming"), LOCALAPPDATA=str(directory / "local"))
    installer = dest / "Install.cmd"
    run([installer], env=env)
    app = directory / "local/Programs/Reflow"
    require((directory / "roaming/Microsoft/Windows/Start Menu/Programs/Reflow.cmd").is_file(),
            "Windows shortcut missing")
    run([installer], env=env)
    return app / "reflow.cmd", dest / "Uninstall.cmd"


def install(pkg, directory, env):
    if sys.platform == "win32":
        return windows(pkg, directory, env)
    if sys.platform == "darwin":
        cmd = Path("/usr/local/bin/reflow")
        require(not cmd.exists() and not Path("/Applications/Reflow.app").exists(),
                "refusing to replace an existing app")
        run(["sudo", "installer", "-pkg", pkg, "-target", "/"])
        require(Path("/Applications/Reflow.app/Contents/MacOS/Reflow").is_file(), "missing installed app")
    elif sys.platform == "linux":
        cmd = Path("/usr/bin/reflow")
        require(not cmd.exists() and not Path("/usr/lib/reflow").exists(), "refusing to replace an existing app")
        run(["sudo", "dpkg", "-i", pkg])
    else:
        raise ValueError("unsupported OS")
    return cmd, None


def log_identity(home):
    # A worker replaces its private diagnostic file on startup. A rejection
    # before spawning the worker can leave the previous engine's file intact.
    try:
        stat = (home / "startup-worker.log").stat()
    except FileNotFoundError:
        return None
    return stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns


def startup_reason(home,previous=None):
    """Return bounded failure context for the disposable hosted test only."""
    log = home / "startup-worker.log"
    if not log.exists() or log_identity(home)==previous:
        return []
    with log.open("rb") as src:
        src.seek(max(0,log.stat().st_size-65536))
        lines = src.read().decode("utf-8","replace").splitlines()
    selected = []
    for raw in lines:
        if re.search("(?i)bearer|password|secret|api.key|access.key|auth|cookie|credential|https?://|##|::[a-z]+::",raw):
            continue
        line = re.sub(r"(?i)[a-z0-9_=-]{32,}|(?:/|[A-Z]:\\)\S+", "[redacted]",raw)
        line = re.sub(r"\x1b\[[0-9;]*m","",line)
        selected.append("".join(x for x in line[:500] if x.isprintable()))
    return selected[-20:]


class CapacityRefusal(RuntimeError):
    """A measured refusal before inference, never a protocol failure."""


def workload_options(launch, name, platform, portable=False):
    options = ["--context","4096","--concurrency","1"]
    profiles = [options]
    if platform == "darwin" and (name == "qwen35-08b" or name == "qwen3-06b"):
        # Both 0.8B routes must exercise the release profile. Keep the
        # measured reserve and the planner's additional Mac margin check.
        if name == "qwen35-08b":
            profiles = [options + ["--prefill","256","--reserve-mib","384"]]
        else:
            profiles.append(["--context","1024","--concurrency","1","--prefill","16","--reserve-mib","384"])
    for options in profiles:
        plan = json.loads(launch("plan",name,*options,*(["--portable"] if portable else [])))
        print("Preflight",platform,name,options,plan["fit"],"needed",plan["ram_needed"],
              "available",plan["ram_available"],"reasons",plan["reasons"],flush=True)
        if plan["fit"] == "likely":
            return plan,options
    raise CapacityRefusal("insufficient measured memory or disk on this runner")


def announced_port(path, weights, worker):
    """Wait for the installed CLI to bind loopback before contacting it."""
    raw = path.read_bytes()
    if not raw.endswith(b"\n"):
        return None
    data = json.loads(raw)
    port = data.get("port")
    require(data.get("host")=="127.0.0.1" and type(port) is int and 0<port<=65535
            and data.get("sha256")==weights and data.get("worker_sha256")==worker
            and data.get("session"),"unexpected installed service announcement")
    return port, data["session"]


def verify_profile(launch, home, name, port, expected):
    """Recheck the stored file and exercise reversible setup after the worker exits."""
    info = json.loads(launch("list"))
    require(len(info)==1 and info[0]["sha256"]==expected and info[0]["name"]==name,
            "download mismatch")
    launch("connect", name, "--port", str(port))
    require((home / "codex/config.toml").is_file(), "missing isolated profile")
    launch("disconnect")
    require(not (home / "codex/config.toml").exists(), "profile retained")
    return info[0]["sha256"]


def capacity_exit(exit_code, diagnostic, native_lines):
    if exit_code != 1:
        return False
    if diagnostic.strip() in {"reflow: cannot admit workload: RAM or host reserve exceeded",
                              "reflow: cannot admit workload: " + MAC_MARGIN_REASON}:
        return True
    return any(re.search(r"execution planning in host-ram: \d+ bytes are required but \d+ are available",
                         line) for line in native_lines)


def results_of_round(results):
    """Record only the allowlisted outcome for each installed protocol check."""
    checks = {}
    for result in results:
        key = result["wire"] + "." + result["check"]
        require(key not in checks, "duplicate test outcome")
        if result["passed"]:
            if result["check"] == "cancel":
                require(result["observed_cancellations"] == 1, "unconfirmed cancellation")
            checks[key] = "pass"
        else:
            require(result["check"] == "tools" and result["reason"] == "second lookup missing"
                    and result["failure"] == "ValueError", "unexpected protocol failure")
            checks[key] = "second lookup missing"
    return checks


def interruption_checks(port, key, name):
    """Use distinct prompt-cache partitions on the installed Magnitude worker."""
    base = "Local test. " * 65
    follow = base + "Write only the numbers from 1 through 5 separated by commas."
    reference = check_completion(port, key, request_body(name, follow, "reference"))
    rows = []
    for i in range(3):
        for phase, suffix in (("prefill", "Check every number. " * 450 + "What is 12 plus 13?"),
                              ("decode", "Count from one to a hundred in words.")):
            # Share a partition only between the interruption and its follow-up.
            salt = f"installed-{i}-{phase}"
            before = status_at(port,key)["counters"]["cancelled"]
            point = interrupt(port, key, request_body(name, base + suffix, salt), phase)
            actual = check_completion(port, key, request_body(name, follow, salt))
            count = status_at(port,key)["counters"]["cancelled"] - before
            require(count == 1 and actual == reference, "interruption or follow-up mismatch")
            rows.append(dict(phase=phase, observed=point, result=actual, cancellations=count))
            print("Installed interruption", i, phase, point, actual, flush=True)
    return dict(reference=reference, rows=rows)


def exercise(cmd, directory, env, name, portable=False, *, inspect_calls=None):
    engine = "llama" if portable else CATALOG[name]["engine"]
    home = directory / ("data-" + name)
    arguments = [str(cmd), "--home", str(home)]
    def launch(*args):
        return run([*arguments, *args], env=env, cwd=directory, capture_output=True, text=True).stdout
    require(__version__ in launch("--version"), "wrong installed version")
    app = (cmd.parent if os.name == "nt" else Path("/Applications/Reflow.app/Contents/Resources")
           if sys.platform == "darwin" else Path("/usr/lib/reflow"))
    cli_binary = json.loads((app / "reflow/bin" / (engine+".json")).read_text())
    require(digest(app / "reflow/bin" / cli_binary["binary"]) == cli_binary["sha256"], "changed CPU binary")
    if sys.platform != "linux" and name == "qwen3-06b":
        # Use the installed modules from a new working directory with no
        # checkout on sys.path. The Linux job opens its window via Xvfb.
        desktop_probe = Path(__file__).with_name("desktop_check.py").resolve()
        run([sys.executable, "-I", "-B", "-c",
             "import runpy,sys; sys.path.insert(0,sys.argv[1]); "
             "sys.argv=[sys.argv[2]]; runpy.run_path(sys.argv[0],run_name='__main__')",
             app, desktop_probe], env=env, cwd=directory)
    # Keep the fit sample adjacent to service startup on the second
    # worker. Repeated full-file reads and long idle delays changed
    # available RAM between successful plans and the next admission.
    key = launch("key").strip()
    plan, workload = workload_options(launch, name, sys.platform, portable)
    require(plan["engine"] == engine, "installer selected wrong worker")
    route = ["--portable"] if portable else []
    require(plan["fit"] == "likely" and plan["sha256"] == CATALOG[name]["sha256"], "preflight refused")
    print("Installed plan", sys.platform, name, plan["ram_needed"], plan["sha256"], flush=True)
    # The second worker uses the exact local file. The installed list and
    # serve commands both verify its digest, without a second fetch pass.
    if not (home/"models"/name/"model.gguf").exists():
        for attempt in range(3):
            try:
                launch("fetch", name, *workload, *route, "--accept-license", "Apache-2.0")
                break
            except subprocess.CalledProcessError as exc:
                if exc.returncode==1 and "download stopped by preflight" in (exc.stderr or ""):
                    raise CapacityRefusal("updated capacity check before transfer") from exc
                print("Fetch exit", exc.returncode, "attempt", attempt+1, flush=True)
                if attempt == 2:
                    raise
    options = ["--tuning-seconds","2"] if engine == "magnitude" else route
    if engine == "magnitude" and sys.platform=="darwin":
        options += ["--threads","2"]
    previous = log_identity(home)
    diagnostic = home / "launch-check.log"
    announcement = home / "service-start.json"
    with diagnostic.open("wb") as log, announcement.open("wb") as output:
        worker = subprocess.Popen([*arguments,"serve",name,*workload,"--port","0",*options],
                                  stdin=subprocess.DEVNULL,stdout=output,stderr=log,
                                  env=dict(env,REFLOW_DIAGNOSTICS="1"),cwd=directory)
    try:
        if sys.platform=="darwin":
            print("Mac capacity at dispatch",engine,name,available_ram(),flush=True)
        due = time.monotonic() + (630 if engine == "magnitude" else 180)
        while worker.poll() is None and time.monotonic() < due:
            notice = announced_port(announcement,plan["sha256"],cli_binary["sha256"])
            if notice:
                port,session = notice
                state = status_at(port,key)
                require(state.get("session")==session,"unexpected installed service session")
                break
            time.sleep(.3)
        else:
            print("Startup exit",worker.poll(),name,flush=True)
            reasons = startup_reason(home,previous)
            for line in reasons:
                print("Worker failure context",line,flush=True)
            if capacity_exit(worker.poll(), diagnostic.read_text(errors="replace"), reasons):
                stage = "worker" if reasons else "application"
                print("Startup capacity refusal",stage,"available now",available_ram(),flush=True)
                raise CapacityRefusal("capacity refused at service startup")
            raise RuntimeError("installed service failed readiness")
        require(state["sha256"] == plan["sha256"] and state["device"] == "cpu"
                and state["worker_sha256"] == cli_binary["sha256"],
                "served model or CPU mismatch")
        require(get(port, "", "/v1/models")[0] == 401, "unprotected service")
        print("Installed worker", sys.platform, name, engine, state["startup_seconds"], flush=True)
        extra = {}
        if engine == "magnitude":
            if inspect_calls:
                inspect_calls(port,key,state,"before")
            else:
                # Historical diagnostic packages predate the hint. The current
                # installation must expose its actual eligibility on this session.
                variant = {"linux":"separate", "darwin":"repeat", "win32":"repeat"}[sys.platform]
                require(state.get("repeat_hint") is True and state.get("tool_hint") == variant,
                        "installed tool profile mismatch")
                if sys.platform == "linux":
                    require(state["threads"] is None and state["batch_threads"] is None
                            and state["tuning_seconds"] == 2, "unmatched Linux launch options")
                extra.update(repeat_hint=True, tool_hint=state["tool_hint"])
                print("Installed instruction", sys.platform, state["tool_hint"], flush=True)
                print("Installed hint",sys.platform,state["worker_sha256"],state["repeat_hint"],flush=True)
            extra["integrity"] = interruption_checks(port, key, name)
            if inspect_calls:
                inspect_calls(port,key,state,"after")
        rounds = []
        for attempt in range(3):
            print("Mixed suite",sys.platform,name,attempt+1,flush=True)
            if attempt==0:
                # Run the user's command from outside the checkout. Do not
                # discard a failed report when the check returns a nonzero status.
                result = subprocess.run([*arguments,"check",name,"--port",str(port)], env=env,
                                        cwd=directory,stdin=subprocess.DEVNULL,capture_output=True,
                                        text=True,timeout=900)
                report = json.loads(result.stdout)
                require(result.returncode==(0 if report["passed"] else 1) and report["mixed"]
                        and report["engine"]==engine and len(report["results"])==12
                        and report["passed"]==all(r["passed"] for r in report["results"]),
                        "installed check command did not report its failures")
                print("Installed diagnostic",sys.platform,name,engine,result.returncode,flush=True)
            else:
                report = replay(port,key,name,mixed=True,timeout=180)
            require(report["stable"] and report["worker"]==cli_binary["sha256"]
                    and report["sha256"]==plan["sha256"] and report["device"]=="cpu"
                    and all(report["workload"][k] == plan["workload"][k]
                            for k in ("context","prefill","concurrency")), "worker changed during replay")
            failures = []
            for result in report["results"]:
                if result["passed"]:
                    print("Installed pass", name, result["wire"], result["check"], flush=True)
                else:
                    failures.append((result["wire"],result["check"],result["failure"],result["reason"]))
            print("Installed outcomes", sys.platform, name, state["worker_sha256"], failures, flush=True)
            require(not failures, "installed interoperability failure")
            rounds.append(results_of_round(report["results"]))
        if engine == "magnitude" or portable:
            check = json.loads(launch("calibrate", name, *workload, "--port", str(port), "--rounds", "2"))
            require(check["worker_sha256"] == cli_binary["sha256"] and check["sha256"] == plan["sha256"]
                    and check["timing"]["attempts"] == 2, "missing local calibration")
            restored = json.loads(launch("plan", name, *workload, *options))
            require(restored.get("calibration") == check["timing"], "installed calibration lost")
            print("Installed calibration", name, check["timing"], flush=True)
    finally:
        if worker.poll() is None:
            if os.name == "nt":
                run(["taskkill", "/pid", str(worker.pid), "/t", "/f"])
            else:
                worker.terminate()
            worker.wait(timeout=30)
        if sys.platform=="linux" and engine=="magnitude" and os.environ.get("REFLOW_RUNNER_TYPE")=="github-hosted":
            # Only look after shutdown. Do not insert any request or copy the cache.
            from research.frozen import snapshot
            from tools.live import cpu_name
            census=dict(cpu=cpu_name(),available=len(os.sched_getaffinity(0)),threads=None,
                         tuning_seconds=2,worker=cli_binary["sha256"])
            try:
                census["inventory"]=snapshot(home/"kernels")
            except (ValueError,OSError):
                census["inventory"]=None
            print("Installed CPU",json.dumps(census,sort_keys=True),flush=True)
    verified = verify_profile(launch,home,name,port,plan["sha256"])
    print("Stored model and reversible profile verified",engine,name,flush=True)
    return home, dict(weights=verified, worker=cli_binary["sha256"],
                      context=plan["workload"]["context"], prefill=plan["workload"]["prefill"],
                      concurrency=plan["workload"]["concurrency"], rounds=rounds, **extra)


def drive_desktop(cmd, root, env, home, *, entries=False):
    """Run only the installed application modules with the isolated test data."""
    app = (cmd.parent if sys.platform=="win32" else Path("/Applications/Reflow.app/Contents/Resources")
           if sys.platform=="darwin" else Path("/usr/lib/reflow"))
    test = Path(__file__).with_name("installed_entry.py" if entries else "desktop_live.py").resolve()
    python = (["xvfb-run","-a","-s","-screen 0 1280x960x24","/usr/bin/python3"]
              if sys.platform=="linux" else [sys.executable])
    argv=[*python,"-I","-B","-c",
          "import runpy,sys; sys.path.insert(0,sys.argv[2]); "
          "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name='__main__')",
          str(test),str(app),str(home)]
    if entries and sys.platform=="linux":
        # The catalog fetch and import are finished. Run every subsequent
        # command, including Xvfb and the two local servers, as the runner.
        import pwd
        owner=pwd.getpwuid(os.getuid()).pw_name
        require(os.geteuid()!=0,"need an unprivileged test account")
        script=('ip link set lo up; owner="$1"; search="$2"; home="$3"; shift 3; '
                'exec runuser -u "$owner" -- env -i PATH="$search" HOME="$home" LANG=C.UTF-8 "$@"')
        argv=["sudo","-n","unshare","--net","/bin/bash","-euc",script,
              "reflow",owner,env["PATH"],str(root),*argv]
    subprocess.run(argv,cwd=root,env=env,stdin=subprocess.DEVNULL,
                   timeout=2350 if entries else 1300,check=True)



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--attest-build", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--desktop-only",action="store_true",help="test a pinned original package on its own")
    mode.add_argument("--entry-only",action="store_true",help="recheck the pinned staging launchers without attestation")
    mode.add_argument("--live-desktop",action="store_true",help="also serve an imported file using the UI")
    args = parser.parse_args()
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("REFLOW_RUNNER_TYPE") == "github-hosted",
            "installation smoke test requires disposable hosted runner")
    directory = args.artifact.resolve()
    expected, name = (directory / "SHA256SUMS").read_text().strip().split("  ")
    pkg = directory / name
    require(name == pkg.name and digest(pkg) == expected and "-native-" in name, "artifact mismatch")
    if args.desktop_only:
        from research.package_calls import FILES
        suffix, original=FILES[sys.platform]
        require(args.attest_build is None and expected==original and name.endswith(suffix),
                "standalone UI control requires the original artifact and cannot attest a release")
    if args.entry_only:
        previous=Path(__file__).resolve().parents[1]/"evidence/qualification/staged-checks.json"
        require(digest(previous)=="15e29eb356f3579fe1b6bc0dce1e9ec0f749971b62d72648abfb8c3b3ec11150",
                "different staging receipt")
        record=json.loads(previous.read_bytes())
        require(args.attest_build is None and record["build"]==49462983634
                and expected==record["installers"][name]["sha256"],
                "launcher rehearsal requires the pinned installer and cannot attest a release")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = {k: v for k,v in os.environ.items() if k.upper() in (
            "PATH", "HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP", "USER", "LANG", "LOCALAPPDATA",
            "APPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "SYSTEMROOT", "WINDIR", "COMSPEC",
            "PATHEXT", "LC_ALL", "SYSTEMDRIVE", "LD_LIBRARY_PATH")}
        cmd, uninstall = install(pkg, root, env)
        order = ("qwen35-08b","qwen3-06b") if sys.platform == "darwin" else ("qwen3-06b","qwen35-08b")
        homes, checks = [], {}

        def check(model, portable=False):
            home, results = exercise(cmd, root, env, model, portable)
            homes.append(home)
            engine = "llama" if portable else CATALOG[model]["engine"]
            checks[model + "/" + engine] = results

        if args.desktop_only or args.entry_only:
            data = root/"data-qwen3-06b"
            launch = [cmd,"--home",data]
            name06 = "qwen3-06b"
            plan = json.loads(run([*launch,"plan",name06,"--context","1024"],env=env,cwd=root,
                                  capture_output=True,text=True).stdout)
            require(plan["fit"]=="likely" and plan["sha256"]==CATALOG[name06]["sha256"],
                    "standalone UI capacity check failed")
            run([*launch,"fetch",name06,"--context","1024","--accept-license","Apache-2.0"],
                env=env,cwd=root,capture_output=True)
            order = ()
        for model in order:
            # Run an independent, lighter check first on a constrained Mac.
            # Stop its worker before querying actual headroom for Magnitude.
            portable_first = sys.platform == "darwin" and model == "qwen35-08b"
            if portable_first:
                print("Checking explicit same-model portable CPU route",flush=True)
                check(model, portable=True)
            check(model)
            if model=="qwen35-08b" and not portable_first:
                # Independent CPU path. Use identical weights and require
                # startup, authentication, replay and reversible setup.
                print("Checking explicit same-model portable CPU route",flush=True)
                check(model, portable=True)
        # Exercise the installed data-only importer with the verified file
        # already downloaded by the portable probe. No extra network access.
        raw = root / "data-qwen3-06b" / "models" / "qwen3-06b" / "model.gguf"
        model = CATALOG["qwen3-06b"]
        target = root / "imported-home"
        local = [str(cmd), "--home", str(target)]
        imported = json.loads(run([*local, "import", "checked", str(raw), "--sha256", model["sha256"],
                                  "--accept-license", model["license"]],
                                  env=env, cwd=root, capture_output=True, text=True).stdout)
        reread = json.loads(run([*local,"list"],env=env,cwd=root,capture_output=True,text=True).stdout)
        require(imported["sha256"]==model["sha256"] and len(reread)==1
                and reread[0]["sha256"]==digest(raw) and reread[0]["name"]=="checked",
                "installed offline import identity mismatch")
        homes.append(target)
        print("Verified local GGUF import",sys.platform,model["sha256"],flush=True)
        if args.desktop_only or args.live_desktop or args.entry_only:
            drive_desktop(cmd,root,env,target,entries=args.entry_only or args.attest_build is not None)
        if uninstall:
            run([uninstall], env=env)
            require(not cmd.exists() and all((h / "models").exists() for h in homes), "uninstall was not reversible")
        require(digest(pkg)==expected, "installed file changed under test")
        if args.attest_build is not None:
            evidence = receipt(os.environ["GITHUB_SHA"],args.attest_build,name,expected,
                               int(os.environ["GITHUB_RUN_ID"]),checks)
            with Path("receipt.json").open("x") as out:
                json.dump(evidence,out,sort_keys=True)
        print("Verified", name, expected, flush=True)


if __name__ == "__main__":
    main()
