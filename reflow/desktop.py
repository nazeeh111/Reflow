"""Native desktop. The CLI and desktop share storage, planning, and serving."""
from __future__ import annotations

import asyncio
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import agent, client, conformance
from .cli import describe, run_server
from .engine import executable
from .models import CATALOG, GiB, Library, token
from .plan import Workload

INK, MUTED, PAPER, HAIR = "#141414", "#555b63", "#ffffff", "#e3e5e7"
BLUE, FOG, RED = "#1d5fbf", "#f2f4f7", "#a62f23"
CONTEXT_OPTIONS = (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536)
LABELS = {"qwen35-08b": "Qwen3.5 0.8B · Q4_K_M", "qwen3-06b": "Qwen3 0.6B · Q8_0",
          "qwen35-2b": "Qwen3.5 2B · Q4_K_M", "qwen35-4b": "Qwen3.5 4B · Q4_K_M"}


def gib(size):
    return "Unknown" if size is None else f"{size/GiB:,.2f} GiB"


def fit_advice(plan):
    """Preserve the requested concurrency if a smaller context on the menu fits."""
    reasons = " · ".join(plan["reasons"])
    if plan["fit"] != "over-budget" or (plan.get("disk_margin") or 0) < 0:
        return reasons
    ceiling = plan.get("estimated_context_limit")
    workload = plan["workload"]
    if ceiling and ceiling < workload["context"]:
        choice = next((n for n in reversed(CONTEXT_OPTIONS) if workload["prefill"] <= n <= ceiling), None)
        if choice:
            count = workload["concurrency"]
            slots = "one slot" if count == 1 else f"{count} slots"
            return f"{reasons} · Keep {slots} and try {choice:,} tokens per request."
    slots = plan.get("estimated_slot_limit")
    if slots and slots < workload["concurrency"]:
        label = "one request" if slots == 1 else f"{slots} parallel requests"
        return f"{reasons} · Try {label} at this context."
    return reasons


def segments(plan):
    reserve = plan["workload"]["reserve"]
    pairs = [("Weights", plan["weights"], INK),
             ("KV cache", plan["kv"], BLUE),
             ("Working memory", plan["recurrent"] + plan["workspace"], "#9399a2"),
             ("System reserve", reserve, "#d4d8de")]
    assert sum(x[1] for x in pairs) == plan["ram_needed"] + reserve
    return pairs


def memory_bar(plan, width):
    available = plan["ram_available"]
    amounts = segments(plan)
    needed = sum(v for _, v, _ in amounts)
    scale = max(needed, available or 0)
    regions, cursor = [], 0
    for label, value, color in amounts:
        left = round(width * cursor / scale)
        cursor += value
        regions.append((left, round(width * cursor / scale), label, color))
    return regions, None if available is None else round(width * available / scale)


class Desktop:
    def __init__(self, root, home):
        self.root, self.home = root, home
        self.library = Library(home)
        root.title("Reflow")
        root.geometry("876x728")
        root.minsize(710, 650)
        root.configure(bg=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.events, self.stop = queue.Queue(), threading.Event()
        self.server_thread = None
        self.ready, self.busy, self.closing = False, False, False
        self.model, self.context, self.slots = tk.StringVar(), tk.StringVar(value="4096"), tk.StringVar(value="1")
        self.plan = None
        self.model_names = []
        self.changed = None
        self.dividers = []
        self.compact = None
        self.keys = {}
        family = "Helvetica" if root.tk.call("tk", "windowingsystem") == "aqua" else "TkDefaultFont"
        if family == "TkDefaultFont":
            family = root.tk.call("font", "actual", "TkDefaultFont", "-family")
        self.face = family
        self.mono = root.tk.call("font", "actual", "TkFixedFont", "-family")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TButton", background=FOG, foreground=INK, borderwidth=1, bordercolor=HAIR,
                        lightcolor=FOG, darkcolor=FOG, focuscolor="#9399a2", padding=(12,8), font=(family, 12))
        style.map("TButton", background=[("active", "#e5e7ea")], foreground=[("disabled", "#757b82")])
        style.configure("Go.TButton", background=INK, foreground=PAPER, bordercolor=INK,
                        lightcolor=INK, darkcolor=INK, focuscolor=PAPER)
        style.map("Go.TButton", background=[("disabled", "#d8dce0"), ("active", "#34393d")],
                  foreground=[("disabled", "#545b62")])
        style.configure("TCombobox", padding=7, fieldbackground=PAPER, background=PAPER, bordercolor="#c8ccd2")
        style.map("TCombobox", fieldbackground=[("readonly", PAPER)], foreground=[("readonly", INK)])
        style.configure("TSpinbox", padding=7, fieldbackground=PAPER, background=PAPER, bordercolor="#c8ccd2")
        body = tk.Frame(root, bg=PAPER)
        self.body = body
        body.pack(fill="both", expand=True, padx=32, pady=23)
        top = self.row(body)
        mark = tk.Canvas(top, bg=PAPER, width=32, height=28, highlightthickness=0)
        mark.pack(side="left", padx=(0,8))
        for x, y, w in ((1, 4, 25), (1, 12, 10), (15, 12, 15), (15, 20, 10)):
            mark.create_rectangle(x, y, x+w, y+5, fill=INK, outline="")
        self.label(top, "Reflow", 18, bold=True).pack(side="left")
        self.status = self.label(top, "Server stopped", 12, MUTED)
        self.status.pack(side="right")
        self.rule(body, 16)
        fields = self.row(body)
        for i, label in enumerate(("Local model", "Tokens per request", "Parallel requests")):
            fields.grid_columnconfigure(i, weight=(4 if i == 0 else 1))
            self.label(fields, label, 12, bold=True).grid(row=0, column=i, sticky="w", pady=(0,8))
        self.selector = ttk.Combobox(fields, textvariable=self.model, state="readonly", width=24, font=(family,12))
        self.ctx = ttk.Combobox(fields, textvariable=self.context, state="readonly",
                                values=tuple(map(str, CONTEXT_OPTIONS)), width=12)
        self.parallel = ttk.Spinbox(fields, textvariable=self.slots, from_=1, to=32, width=10)
        for i, widget in enumerate((self.selector, self.ctx, self.parallel)):
            widget.grid(row=1, column=i, sticky="ew", padx=(0,14 if i < 2 else 0))
        middle = self.row(body, (25,0))
        self.middle = middle
        self.verdict = self.label(middle, "Reading available memory…", 18, bold=True)
        self.verdict.pack(side="left")
        self.total = self.label(middle, "", 14, mono=True)
        self.total.pack(side="right")
        self.explanation = self.label(body, "CPU estimate", 12, MUTED)
        self.explanation.pack(anchor="w", pady=(5,13))
        self.graph = tk.Canvas(body, height=24, highlightthickness=0, bg=PAPER)
        self.graph.pack(fill="x")
        self.graph.bind("<Configure>", lambda _: self.draw())
        self.legend = self.row(body, (7,0))
        self.figures = []
        for i in range(4):
            self.legend.grid_columnconfigure(i, weight=1, uniform="legend")
            name = self.label(self.legend, "", 11, MUTED)
            value = self.label(self.legend, "", 13, mono=True)
            name.grid(row=0, column=i, sticky="w")
            value.grid(row=1, column=i, sticky="w", pady=(4,0))
            self.figures.append((name, value))
        self.rule(body, 17)
        model = self.row(body)
        self.details = self.label(model, "Model library", 13, bold=True)
        self.details.pack(side="left")
        self.button(model, "Import GGUF", self.import_model, "import").pack(side="right")
        self.button(model, "Download", self.fetch, "fetch").pack(side="right", padx=(0,8))
        self.identity = self.label(body, "", 11, MUTED, mono=True)
        self.identity.pack(anchor="w", pady=(4,0))
        self.rule(body, 15)
        serve = self.row(body)
        self.label(serve, "Local server", 13, bold=True).pack(side="left")
        self.portable = tk.BooleanVar(value=False)
        style.configure("CPU.TCheckbutton",background=PAPER,foreground=INK,font=(family,11))
        self.portable_box = ttk.Checkbutton(serve,text="Portable CPU",variable=self.portable,
                                             command=self.schedule,style="CPU.TCheckbutton")
        self.portable_box.pack(side="left",padx=(14,0))
        self.button(serve, "Start server", self.toggle, "server", True).pack(side="right")
        self.button(serve, "Calibrate", self.calibrate, "calibrate").pack(side="right", padx=8)
        service = self.row(body)
        self.label(service, "127.0.0.1:9527  ·  CPU  ·  Authentication required", 11, MUTED).pack(side="left")
        self.tool_box = None
        self.tool_settings = tk.BooleanVar(value=False)
        if sys.platform == "linux":
            self.tool_box = ttk.Checkbutton(service, text="2 s tuning + tool hint", variable=self.tool_settings,
                                            command=lambda: self.schedule(keep_tool=True), style="CPU.TCheckbutton")
            self.tool_box.pack(side="right")
        self.rule(body, 15)
        agents = self.row(body)
        self.label(agents, "Codex", 13, bold=True).pack(side="left")
        self.button(agents, "Connect Codex", self.connect, "agent").pack(side="right")
        self.button(agents, "Check APIs", self.check_apis, "check").pack(side="right", padx=8)
        self.agent_note = self.label(body, "An isolated profile preserves existing settings.", 11, MUTED)
        self.agent_note.pack(anchor="w")
        self.note = self.label(body, "", 11, MUTED)
        self.note.configure(wraplength=650, justify="left", anchor="w")
        self.note.pack(fill="x", pady=(15,0))
        root.bind("<Configure>", self.layout)
        self.layout()
        self.refresh_names()
        for variable in (self.model, self.context, self.slots):
            variable.trace_add("write", self.schedule)
        root.after(50, self.pump)
        self.schedule()
        root.bind("<Escape>", lambda _: self.stop.set() if self.server_thread else None)

    def row(self, parent, pady=0):
        widget = tk.Frame(parent, bg=PAPER)
        widget.pack(fill="x", pady=pady)
        return widget

    def rule(self, parent, margin):
        line = tk.Frame(parent, height=1, bg=HAIR)
        self.dividers.append((line, margin))
        line.pack(fill="x", pady=margin)

    def layout(self, event=None):
        if event is not None and event.widget != self.root:
            return
        width = max(self.root.winfo_width(), 710)
        self.note.configure(wraplength=width-72)
        compact = self.root.winfo_height() < 760
        if self.compact == compact:
            return
        self.compact = compact
        self.body.pack_configure(padx=24 if compact else 32, pady=12 if compact else 23)
        self.middle.pack_configure(pady=(12 if compact else 25, 0))
        self.note.pack_configure(pady=(8 if compact else 15, 0))
        for line, margin in self.dividers:
            line.pack_configure(pady=8 if compact else margin)

    def label(self, parent, title, size, color=INK, bold=False, mono=False):
        return tk.Label(parent, text=title, padx=0, pady=0, bg=PAPER, fg=color,
                        font=(self.mono if mono else self.face, size, "bold" if bold else "normal"))

    def button(self, frame, title, command, name, primary=False):
        b = ttk.Button(frame, text=title, command=command, style="Go.TButton" if primary else "TButton")
        self.keys[name] = b
        return b

    def refresh_names(self, select=None):
        names = set(CATALOG)
        for path in self.library.root.iterdir():
            if not path.is_symlink() and (path / "model.gguf").is_file():
                names.add(path.name)
        self.model_names = list(CATALOG) + sorted(names.difference(CATALOG))
        self.selector["values"] = [LABELS.get(n, n) for n in self.model_names]
        self.selector.current(self.model_names.index(select) if select in self.model_names else 0)

    def current(self):
        idx = self.selector.current()
        if idx < 0:
            raise ValueError("Select a model.")
        return self.model_names[idx], Workload(int(self.context.get()), int(self.slots.get()))

    def schedule(self, *_, keep_tool=False):
        if not keep_tool:
            self.tool_settings.set(False)
        if self.changed:
            self.root.after_cancel(self.changed)
        self.changed = self.root.after(180, self.refresh)
        self.plan = None
        self.agent_note.configure(text="Checking this model…")
        self.controls()

    def controls(self):
        running = self.server_thread is not None
        installed = bool(self.plan and self.library.path(self.plan["name"]).is_file())
        fits = bool(self.plan and self.plan["fit"] == "likely")
        linked = (self.home / "codex" / "reflow.json").is_file()
        lock = running or self.busy
        self.portable_box.configure(state="disabled" if lock else "normal")
        if self.tool_box is not None:
            available = self.plan and self.plan.get("tool_settings")
            self.tool_box.configure(state="normal" if available and not lock else "disabled")
        self.selector.configure(state="disabled" if lock else "readonly")
        self.ctx.configure(state="disabled" if lock else "readonly")
        self.parallel.configure(state="disabled" if lock else "normal")
        self.keys["agent"].configure(text="Disconnect" if linked else "Connect Codex")
        self.keys["server"].configure(text="Stop server" if running else "Start server")
        resume = bool(self.plan and self.plan.get("partial_bytes"))
        self.keys["fetch"].configure(text="Installed" if installed else "Resume" if resume else "Download")
        enabled = {"import": not lock, "fetch": not lock and fits and not installed,
                   "agent": not self.busy and (installed or linked),
                   "server": running or (installed and fits and not lock),
                   "check": self.ready and not self.busy,
                   "calibrate": self.ready and not self.busy}
        for name, available in enabled.items():
            self.keys[name].configure(state="normal" if available else "disabled")

    def refresh(self):
        self.changed = None
        if self.busy or self.closing:
            return
        try:
            name, w = self.current()
        except ValueError:
            self.verdict.configure(text="Check request limits", fg=RED)
            self.note.configure(text="Use a number of parallel requests between 1 and 32.")
            self.graph.delete("all")
            self.total.configure(text="")
            for k, v in self.figures:
                k.configure(text="")
                v.configure(text="")
            return
        portable = self.portable.get()
        tuning = 2 if self.tool_settings.get() else None
        self.job(lambda: describe(self.home, name, w, "cpu", portable=portable, tuning_seconds=tuning),
                 self.show_plan, "Checking workload and file integrity…")

    def show_plan(self, plan):
        if self.tool_settings.get() and not plan.get("tool_settings"):
            self.schedule()
            return
        self.plan = plan
        finding = plan.get("tool_observation") or plan.get("agent_observation")
        self.agent_note.configure(text=finding["summary"] if finding else "No agent trial for this model and worker.")
        installed = self.library.path(plan["name"]).is_file()
        fits = plan["fit"] == "likely"
        title = {"likely": "Likely to fit", "over-budget": "Over budget", "unknown": "Fit uncertain"}[plan["fit"]]
        self.verdict.configure(text=title, fg=INK if fits else RED)
        self.total.configure(text=gib(plan["ram_needed"]) + " estimated")
        self.explanation.configure(text=f'{gib(plan["ram_available"])} available now  ·  '
                                        f'{plan["workload"]["concurrency"]} request slots  ·  No prefix reuse assumed')
        for pair, (name, size, color) in zip(self.figures, segments(plan)):
            pair[0].configure(text=name)
            pair[1].configure(text=gib(size), fg=BLUE if color == BLUE else INK)
        self.details.configure(text=f'{"Verified" if installed else "Catalog"}  ·  {plan["license"]}')
        self.identity.configure(text=f'SHA-256  {plan["sha256"][:20]}…     '
                                     + ("Magnitude" if plan["engine"] == "magnitude" else "llama.cpp"))
        msg = fit_advice(plan)
        if fits:
            msg = "Ready to serve locally." if installed else (
                f'Up to {gib(plan["disk_needed"])} more disk space · Download requires a network connection.')
            try:
                executable(plan["engine"])
            except FileNotFoundError as exc:
                msg = str(exc)
            if plan.get("calibration"):
                result = plan["calibration"]
                msg += "  " + client.calibration_summary(result)
        self.note.configure(text=msg, fg=MUTED if fits else RED)
        self.draw()
        self.controls()

    def draw(self):
        self.graph.delete("all")
        if not self.plan:
            return
        width = self.graph.winfo_width()
        regions, edge = memory_bar(self.plan, width)
        self.graph.create_rectangle(0, 2, width, 20, fill=FOG, outline="")
        for lo, hi, key, color in regions:
            if key == "KV cache":
                count = self.plan["workload"]["concurrency"]
            else:
                count = 1
            for i in range(count):
                x, y = lo + round(i*(hi-lo)/count), lo + round((i+1)*(hi-lo)/count)
                if y > x:
                    self.graph.create_rectangle(x, 2, max(x+1, y-1), 20, fill=color, outline="")
        if edge is not None and edge < width:
            self.graph.create_line(edge, 0, edge, 24, fill=RED, width=2)

    def job(self, fn, after, label):
        if self.busy:
            return
        self.busy = True
        self.controls()
        self.note.configure(text=label, fg=MUTED)
        def run():
            try:
                self.events.put(("ok", after, fn()))
            except Exception as exc:
                self.events.put(("error", None, str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def pump(self):
        while not self.events.empty():
            kind, fn, value = self.events.get_nowait()
            if kind == "server-ready":
                self.ready = True
                self.status.configure(text="Serving locally", fg=BLUE)
                self.note.configure(text="Local service is ready. Esc stops the server.", fg=MUTED)
            elif kind == "server-exit":
                self.ready, self.server_thread = False, None
                self.status.configure(text="Server stopped", fg=MUTED)
                self.note.configure(text=value or "The local server has stopped.", fg=RED if value else MUTED)
            else:
                self.busy = False
                if kind == "error":
                    self.note.configure(text=value, fg=RED)
                else:
                    fn(value)
            self.controls()
        if self.closing and not self.server_thread and not self.busy:
            self.root.destroy()
            return
        self.root.after(60, self.pump)

    def fetch(self):
        name, w = self.current()
        spec = CATALOG[name]
        if not messagebox.askyesno("Download weights", f'{LABELS[name]}\n{spec["license"]}\n'
                                    f'{spec["url"]}\n\nPublisher SHA-256\n{spec["sha256"]}\n\n'
                                    "Confirm you may use these weights under this license and download them?"):
            return
        portable = self.portable.get()
        tuning = 2 if self.tool_settings.get() else None
        def download():
            if describe(self.home, name, w, "cpu", download=True, portable=portable, tuning_seconds=tuning)["fit"] != "likely":
                raise ValueError("Available memory or disk space changed. Check fit again.")
            return self.library.install(name, spec["license"], spec["sha256"])
        self.job(download, lambda _: self.schedule(keep_tool=True), "Downloading and verifying. Interrupted transfers can resume.")

    def import_model(self):
        source = filedialog.askopenfilename(filetypes=[("GGUF weights", "*.gguf")])
        if not source:
            return
        data = []
        for prompt in ("Local name, using lowercase letters, numbers or hyphens",
                       "SHA-256 from a trusted publisher", "License ID you accept for these weights"):
            value = simpledialog.askstring("Import local weights", prompt, parent=self.root)
            if not value:
                return
            data.append(value.strip())
        name, sha, license_id = data
        self.job(lambda: self.library.install(name, license_id, sha, Path(source)),
                 lambda _: self.refresh_names(name), "Verifying your GGUF before adding it…")

    def toggle(self):
        if self.server_thread:
            self.status.configure(text="Stopping…")
            self.stop.set()
            return
        name, w = self.current()
        self.stop.clear()
        portable = self.portable.get()
        tuning = 2 if self.tool_settings.get() else None
        def ready(info):
            if tuning and info.get("tool_hint") != "separate":
                raise ValueError("The tested worker changed. Refresh the plan before trying the tool hint.")
            self.events.put(("server-ready", None, None))
        def run():
            error = None
            try:
                asyncio.run(run_server(self.home, name, w, stop=self.stop, portable=portable,
                                       tuning_seconds=tuning, ready=ready))
            except Exception as exc:
                error = str(exc)
                if not portable and "engine exited during startup" in error:
                    error += " Try Portable CPU with the same model."
            self.events.put(("server-exit", None, error))
        self.status.configure(text="Starting…")
        self.server_thread = threading.Thread(target=run, daemon=False)
        self.server_thread.start()
        self.controls()

    def check_apis(self):
        name, _ = self.current()
        def show(report):
            self.note.configure(text=conformance.describe_results(report),
                                fg=BLUE if report["passed"] else RED)
        self.job(lambda: conformance.local_check(self.home, name), show,
                 "Checking text, JSON and ordered tools. Interrupting one stream per API…")

    def calibrate(self):
        name, w = self.current()
        def show(result):
            t = result["timing"]
            has_time = t["correct"] or t.get("structured", {}).get("correct")
            self.note.configure(text=client.calibration_summary(t), fg=BLUE if has_time else RED)
        self.job(lambda: client.calibrate(self.home, 9527, self.library.load(name), w, "cpu"),
                 show, "Checking local arithmetic at the selected concurrency, including JSON if needed…")

    def connect(self):
        try:
            if (self.home / "codex" / "reflow.json").is_file():
                agent.undo(self.home)
                msg = "Reflow’s Codex profile was removed."
            else:
                name, _ = self.current()
                agent.setup(self.home, name, 9527)
                msg = 'Connected in a separate profile. Start the server and run reflow codex "Describe this folder".'
            self.note.configure(text=msg, fg=MUTED)
        except (ValueError, OSError, KeyError) as exc:
            self.note.configure(text=str(exc), fg=RED)
        self.controls()

    def close(self):
        self.stop.set()
        self.closing = True
        self.status.configure(text="Closing when work stops…")


def main(home):
    root = tk.Tk()
    Desktop(root, home)
    root.mainloop()
