"""Exercise the desktop with a fresh private home and an actual display."""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from pathlib import Path

from reflow.desktop import Desktop
from reflow.guidance import LINUX_WORKER
from reflow.models import GiB


def wait(root, predicate):
    end = time.monotonic() + 45
    while time.monotonic() < end:
        root.update()
        if predicate():
            root.update_idletasks()
            return
        time.sleep(.02)
    raise TimeoutError("desktop did not reach expected state")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as home:
        root = tk.Tk()
        errors = []
        root.report_callback_exception = lambda kind, value, trace: errors.append(str(value))
        ui = Desktop(root, Path(home))
        try:
            wait(root, lambda: not ui.busy and ui.plan is not None)
            if ui.plan["name"] != "qwen35-08b" or ui.ready:
                raise AssertionError("bad starting model or running state")
            if not ui.keys["server"].instate(["disabled"]):
                raise AssertionError("start enabled without local weights")
            if not ui.keys["check"].instate(["disabled"]):
                raise AssertionError("mixed checks need an active server")
            # This verifies the desktop action, not model correctness. The
            # installed CLI separately executes all twelve live probes.
            ui.ready = True
            ui.controls()
            sample = dict(stable=True,passed=False,results=[
                dict(check="tools",wire=api,passed=False,reason="second lookup missing")
                for api in ("messages","chat","responses")]+[dict(passed=True) for _ in range(9)])
            with patch("reflow.conformance.local_check",return_value=sample) as fixture:
                ui.keys["check"].invoke()
                wait(root,lambda: not ui.busy)
                fixture.assert_called_once_with(Path(home),"qwen35-08b")
                if "9/12" not in ui.note.cget("text") or "second lookup" not in ui.note.cget("text"):
                    raise AssertionError("desktop obscured a failed mixed check")
            ui.ready = False
            ui.controls()
            if sys.platform == "linux":
                # The client-only build lacks a real worker. Use a digest fixture only
                # for its control transitions. Exercise the real digest after install.
                if ui.plan.get("tool_settings"):
                    if ui.plan["tool_settings"]["worker_sha256"] != LINUX_WORKER:
                        raise AssertionError("unverified Linux profile")
                    ui.tool_box.invoke()
                    wait(root, lambda: ui.plan and ui.plan["tuning_seconds"] == 2)
                    if "360/360" not in ui.agent_note.cget("text") or ui.keys["server"].instate(["!disabled"]):
                        raise AssertionError("profile estimate launched a worker or lost its observation")
                    print("Verified installed Linux tool setting before download", flush=True)
                else:
                    if not ui.tool_box.instate(["disabled"]):
                        raise AssertionError("worker identity is required")
                    with patch("reflow.cli.executable",return_value=Path(home)/"fixture"), \
                            patch("reflow.cli.digest",return_value=LINUX_WORKER):
                        ui.schedule()
                        wait(root, lambda: ui.plan and ui.plan.get("tool_settings"))
                        ui.tool_box.invoke()
                        wait(root, lambda: ui.plan and ui.plan["tuning_seconds"] == 2)
                        if "360/360" not in ui.agent_note.cget("text"):
                            raise AssertionError("missing instruction evidence")
            elif ui.tool_box is not None:
                raise AssertionError("Linux-only control on another platform")
            original = ui.plan["sha256"]
            ui.portable_box.invoke()
            wait(root, lambda: ui.plan and ui.plan["engine"]=="llama")
            if ui.tool_settings.get() or ui.plan["tuning_seconds"] is not None:
                raise AssertionError("portable worker inherited the Linux instruction profile")
            if ui.plan["sha256"] != original or ui.plan["agent_observation"] is not None:
                raise AssertionError("portable CPU route changed identity or borrowed another benchmark")
            if not ui.plan.get("tool_observation") or "Portable CPU" not in ui.agent_note.cget("text"):
                raise AssertionError("missing worker-specific two-call evidence")
            ui.portable_box.invoke()
            wait(root, lambda: ui.plan and ui.plan["engine"]=="magnitude")
            ui.selector.current(ui.model_names.index("qwen35-4b"))
            wait(root, lambda: ui.plan and ui.plan["name"] == "qwen35-4b")
            if "0/32" not in ui.agent_note.cget("text") or list(Path(home).rglob("*.gguf")):
                raise AssertionError("missing pre-download coding results")
            print("Verified code diagnosis warning before download", flush=True)
            ui.selector.current(ui.model_names.index("qwen3-06b"))
            wait(root, lambda: ui.plan and ui.plan["name"] == "qwen3-06b")
            ui.slots.set("4")
            wait(root, lambda: ui.plan and ui.plan["workload"]["concurrency"] == 4)
            if ui.plan["kv"] != 7 * GiB // 4:
                raise AssertionError("incorrect slot update")
            # Fixed capacity reproduces an over-budget case across hosted OS images.
            with patch("reflow.plan.available_ram",return_value=4*GiB):
                ui.context.set("32768")
                wait(root, lambda: ui.plan and ui.plan["workload"]["context"] == 32768)
                if ("Keep 4 slots and try 4,096 tokens" not in ui.note.cget("text") or
                        not ui.keys["fetch"].instate(["disabled"])):
                    raise AssertionError("desktop did not preserve requested concurrency")
                ui.context.set("4096")
                wait(root, lambda: ui.plan and ui.plan["workload"]["context"] == 4096)
                if ui.plan["fit"]!="likely" or ui.slots.get()!="4":
                    raise AssertionError("suggested context did not fit")
            ui.schedule()
            wait(root, lambda: ui.plan and ui.changed is None and not ui.busy)
            # A hosted desktop may have less usable space than the design
            # canvas. Keep title bar and OS taskbar space outside every probe.
            max_w, max_h = root.maxsize()
            max_w = max(710, min(max_w, root.winfo_screenwidth()-28))
            max_h = max(650, min(max_h, root.winfo_screenheight()-128))
            print("Test display", root.winfo_screenwidth(), root.winfo_screenheight(),
                  "usable", max_w, max_h, flush=True)
            checked = set()
            for target_w, target_h in ((710,650), (876,728), (1120,810)):
                w, h = min(target_w, max_w), min(target_h, max_h)
                root.geometry(f"{w}x{h}+0+0")
                wait(root, lambda: root.winfo_width() == w and root.winfo_height() == h)
                checked.add((w,h))
                print("Content request", ui.body.winfo_reqwidth(), ui.body.winfo_reqheight(),
                      "allocated", ui.body.winfo_width(), ui.body.winfo_height(), flush=True)
                bounds = []
                def inspect(parent):
                    for child in parent.winfo_children():
                        if not child.winfo_ismapped():
                            raise AssertionError(f"unmapped content {child}")
                        x = child.winfo_rootx() - root.winfo_rootx()
                        y = child.winfo_rooty() - root.winfo_rooty()
                        x1 = x + child.winfo_width()
                        y1 = y + child.winfo_height()
                        if x < -1 or y < -1 or x1 > w+1 or y1 > h+1:
                            raise AssertionError(f"clipped {child}: {x,y,x1,y1} in {w,h}")
                        if isinstance(child, tk.Label) and child.winfo_reqwidth() > child.winfo_width()+2:
                            raise AssertionError(f"label clipped: {child.cget('text')}")
                        if isinstance(child, tk.Label) and child.winfo_reqheight() > child.winfo_height()+2:
                            raise AssertionError(f"row clipped: {child.cget('text')}")
                        bounds.append((x,y,x1,y1))
                        inspect(child)
                inspect(root)
                print(f"{w}x{h} checked {len(bounds)} widgets")
                if args.capture and w == 876 and shutil.which("import"):
                    subprocess.run(["import", "-window", str(root.winfo_id()), str(args.capture)], check=True)
            if len(checked) < 2:
                raise AssertionError("display too small for a resize test")
            ui.slots.set("0")
            wait(root, lambda: ui.plan is None and ui.changed is None)
            if not ui.keys["fetch"].instate(["disabled"]):
                raise AssertionError("invalid concurrency allowed")
            ui.slots.set("2")
            wait(root, lambda: ui.plan and ui.plan["workload"]["concurrency"] == 2)
            if errors:
                raise AssertionError(errors)
        finally:
            root.destroy()


if __name__ == "__main__":
    main()
