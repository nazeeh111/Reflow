"""Drive the installed UI with a real imported model in a disposable home."""
from pathlib import Path
import json
import sys
import time
import tkinter as tk

from reflow import agent, client, desktop
from reflow.client import status_at
from reflow.models import CATALOG, digest, token


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def exercise(app, home):
    require(Path(desktop.__file__).resolve().parent == app.resolve()/"reflow", "unexpected UI source")
    weights = CATALOG["qwen3-06b"]["sha256"]
    manifest = json.loads((app/"reflow/bin/llama.json").read_bytes())
    binary = app/"reflow/bin"/manifest["binary"]
    require(digest(binary) == manifest["sha256"], "unexpected portable worker")
    require(not (home/"codex").exists() and not (home/"calibration.json").exists(), "expected an unused import")
    root = tk.Tk()
    failed = []
    root.report_callback_exception = lambda kind, value, trace: failed.append(kind.__name__)
    ui = desktop.Desktop(root, home)

    def wait(condition, stage, timeout=90):
        end = time.monotonic()+timeout
        while time.monotonic() < end:
            root.update()
            require(not failed, "desktop event error during "+stage)
            if condition():
                return
            time.sleep(.035)
        raise TimeoutError("desktop timeout during "+stage)

    def press(name):
        widget = ui.keys[name]
        require(widget.winfo_viewable() and widget.instate(["!disabled"]), "unavailable button "+name)
        widget.invoke()

    try:
        wait(lambda: ui.plan and not ui.busy, "first plan")
        ui.selector.current(ui.model_names.index("checked"))
        ui.ctx.set("1024")
        wait(lambda: ui.plan and not ui.busy and ui.plan["name"]=="checked"
             and ui.plan["workload"]["context"]==1024, "imported plan")
        require(ui.plan["fit"]=="likely" and ui.plan["sha256"]==weights, "imported plan cannot serve")
        require(ui.keys["fetch"].instate(["disabled"]), "download offered for installed file")
        press("agent")
        _, profile = agent.verified(home)
        require((profile["model"],profile["port"])==("checked",9527), "wrong connected profile")
        press("agent")
        require(not (home/"codex/config.toml").exists() and not (home/"codex/reflow.json").exists(),
                "disconnect retained test profile")
        press("server")
        wait(lambda: ui.ready or ui.server_thread is None, "service readiness", 300)
        require(ui.ready, "desktop server failed")
        key = token(home)
        before = status_at(9527,key)
        require((before["model"],before["sha256"],before["worker_sha256"],before["device"]) ==
                ("checked",weights,manifest["sha256"],"cpu") and before["workload"]==ui.plan["workload"],
                "served wrong file or profile")
        require(before["engine"]=="llama" and ui.keys["fetch"].instate(["disabled"]), "unexpected engine state")
        press("check")
        wait(lambda: not ui.busy, "stream check", 600)
        after = status_at(9527,key)
        delta = {k:after["counters"][k]-before["counters"][k] for k in
                 ("cancelled","responses_started","responses_completed","rejected")}
        require(ui.note.cget("text").startswith("12/12 passed.") and before["session"]==after["session"]
                and delta==dict(cancelled=3,responses_started=6,responses_completed=5,rejected=0),
                "live API checks or counters failed")
        press("calibrate")
        wait(lambda: not ui.busy, "calibration", 300)
        measured = json.loads((home/"calibration.json").read_bytes())
        timing = measured["timing"]
        require(measured["sha256"]==weights and measured["worker_sha256"]==manifest["sha256"]
                and measured["workload"]==ui.plan["workload"] and timing["attempts"]==len(measured["rows"])==3
                and timing["correct"]==sum(x["correct"] for x in measured["rows"])
                and all(not row["error"] for row in measured["rows"])
                and ui.note.cget("text").startswith("Calibration "), "calibration not observed")
        if hasattr(client, "calibration_summary"):
            require(ui.note.cget("text")==client.calibration_summary(timing) and
                    sum(timing["outcomes"].values())==3 and timing["outcomes"]["correct"]==timing["correct"] and
                    (timing["p50_accepted_ms"] is None)==(timing["correct"]==0), "wrong calibration summary")
        structured = timing.get("structured")
        if hasattr(client,"_structured_sum") and timing["outcomes"]["unexpected_text"]==3:
            extra = measured["structured_rows"]
            require(timing["total_attempts"]==6 and len(extra)==structured["attempts"]==3
                    and structured["correct"]==sum(r["correct"] for r in extra)
                    and sum(structured["outcomes"].values())==3
                    and (structured["p50_accepted_ms"] is None)==(structured["correct"]==0)
                    and timing["calibration_seconds"]>=timing["text_seconds"]+structured["calibration_seconds"]
                    and "JSON" in ui.note.cget("text") and not any(r["error"] for r in extra),
                    "structured calibration was not separately accounted")
        press("server")
        wait(lambda: ui.server_thread is None, "shutdown")
        require(not ui.ready and ui.keys["check"].instate(["disabled"]), "controls retained a stopped worker")
        ui.schedule()
        wait(lambda: ui.plan and not ui.busy, "calibration readback")
        require(ui.plan["calibration"]==timing, "desktop lost local calibration")
        return dict(platform=sys.platform, model="checked", weights=weights, worker=manifest["sha256"],
                    context=1024, slots=1, profile_undone=True, stopped=True, mixed=12, **delta,
                    calibration_attempts=3, calibration_correct=timing["correct"],
                    calibration_outcomes=timing.get("outcomes"),structured=structured,
                    calibration_total_s=timing["calibration_seconds"])
    finally:
        ui.stop.set()
        if ui.server_thread:
            ui.server_thread.join(30)
        root.destroy()


if __name__ == "__main__":
    print("DESKTOP_LIVE",json.dumps(exercise(Path(sys.argv[1]),Path(sys.argv[2])),sort_keys=True),flush=True)
