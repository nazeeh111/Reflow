"""An explicit capacity estimate, independent of time measurements."""
from __future__ import annotations

import csv
import os
import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePosixPath

from .models import CATALOG, GiB, MiB

MAC_MARGIN_REASON = "Less than 256 MiB of margin on this Mac. Check Portable CPU or free more memory."


def linux_headroom(available, proc=Path("/proc/self"), fallback=Path("/sys/fs/cgroup")):
    """Apply visible memory limits from the leaf process to its mount root."""
    entries = {}
    if (proc / "cgroup").exists():
        for line in (proc / "cgroup").read_text().splitlines():
            hierarchy, controllers, name = line.split(":",2)
            if hierarchy == "0" and not controllers:
                entries["cgroup2"] = name
            if "memory" in controllers.split(","):
                entries["cgroup"] = name

    def clean(raw):
        path = PurePosixPath(raw)
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError("unknown cgroup namespace")
        return path

    def unescape(field):
        return re.sub(r"\\([0-7]{3})",lambda m:chr(int(m[1],8)),field)

    mounts = []
    if entries and (proc / "mountinfo").exists():
        for line in (proc / "mountinfo").read_text().splitlines():
            left, right = line.split(" - ",1)
            fs, _, options = right.split()[:3]
            if fs not in entries or fs == "cgroup" and "memory" not in options.split(","):
                continue
            origin, target = map(unescape,left.split()[3:5])
            mounts.append((fs,clean(origin),Path(target)))
    if not mounts:
        if not entries:
            entries["cgroup2"] = "/"
        mounts = [(fs,PurePosixPath("/"),fallback if fs=="cgroup2" else fallback/"memory") for fs in entries]

    covered = set()
    for fs,root,mount in mounts:
        group = clean(entries[fs])
        if group == PurePosixPath("/"):
            # A namespace can expose the current group as its own root.
            current = mount
        elif group.is_relative_to(root):
            current = mount / group.relative_to(root)
        else:
            continue
        if not current.is_dir():
            continue
        covered.add(fs)
        while True:
            pairs = (("memory.max","memory.current"),("memory.high","memory.current")) if fs == "cgroup2" else (
                ("memory.limit_in_bytes","memory.usage_in_bytes"),)
            for bound, charge in pairs:
                file = current / bound
                if not file.exists():
                    continue
                ceiling = file.read_text().strip()
                if ceiling == "max":
                    continue
                used = int((current / charge).read_text())
                if used < 0:
                    raise ValueError("invalid memory accounting")
                available = min(available, max(0,int(ceiling)-used))
            if current == mount:
                break
            current = current.parent
    if any(name != "/" and fs not in covered for fs,name in entries.items()):
        raise ValueError("cannot resolve process memory group")
    return available


def available_ram():
    try:
        if platform.system() == "Linux":
            values = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            available = int(values["MemAvailable"].split()[0]) * 1024
            return linux_headroom(available)
        if platform.system() == "Darwin":
            raw = subprocess.check_output(["/usr/bin/vm_stat"], text=True, timeout=5,
                                          stderr=subprocess.DEVNULL)
            page = int(re.search(r"page size of (\d+)", raw)[1])
            counts = dict(re.findall(r"^Pages (free|inactive|speculative):\s+(\d+)", raw, re.M))
            if "free" in counts:
                return sum(map(int, counts.values())) * page
        if os.name == "nt":
            import ctypes

            class Memory(ctypes.Structure):
                _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                    (n, ctypes.c_uint64) for n in ("total", "avail", "page", "free", "virt", "virt_free", "ext")
                ]
            result = Memory()
            result.size = ctypes.sizeof(result)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(result)):
                return result.avail
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError):
        pass
    return None


def gpu_info():
    """Use one unambiguous CUDA-visible GPU. Never expose the UUID or sum device budgets."""
    selector = os.environ.get("CUDA_VISIBLE_DEVICES")
    if selector is not None and not re.fullmatch(r"(?:0|[1-9][0-9]*|GPU-[a-fA-F0-9-]+)", selector):
        return None
    binary = shutil.which("nvidia-smi")
    if not binary:
        return None
    try:
        output = subprocess.check_output(
            [binary, "--query-gpu=index,uuid,name,memory.free,memory.total,driver_version",
             "--format=csv,noheader,nounits"], text=True, timeout=5, stderr=subprocess.DEVNULL)
        devices = []
        for index, uuid, name, free, total, driver in csv.reader(output.splitlines(), skipinitialspace=True):
            if selector is not None:
                if selector.startswith("GPU-"):
                    if not uuid.startswith(selector):
                        continue
                elif index != selector:
                    continue
            if not index.isdecimal() or not name or not 0 <= int(free) <= int(total) or int(total) == 0:
                return None
            devices.append(dict(name=name, free=int(free)*MiB, total=int(total)*MiB, driver=driver))
        return devices[0] if len(devices)==1 else None
    except (OSError, ValueError, csv.Error, subprocess.SubprocessError):
        return None


@dataclass(frozen=True)
class Workload:
    context: int = 4096
    concurrency: int = 1
    prefill: int = 256
    reserve: int = GiB

    def __post_init__(self):
        for n, low, high in ((self.context, 128, 1 << 20), (self.concurrency, 1, 32),
                             (self.prefill, 1, self.context), (self.reserve, 0, 1 << 50)):
            if type(n) is not int or not low <= n <= high:
                raise ValueError(f"workload value {n} outside {low}..{high}")


def _largest(low, high, fits):
    """Largest feasible integer for a monotone capacity constraint, or zero."""
    best = 0
    while low <= high:
        middle = (low + high) // 2
        if fits(middle):
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    return best


def estimate(spec, work, ram, vram=None, device="cpu", disk=None, *, partial_bytes=0):
    """Treat RAM and VRAM as independent, never count unified memory twice."""
    for n in (ram, vram, disk):
        if n is not None and (type(n) is not int or n < 0):
            raise ValueError("invalid byte budget")
    if device not in {"cpu", "cuda", "metal"}:
        raise ValueError("use cpu, metal or cuda")
    for key in ("max_bytes", "context", "kv_bytes", "state_bytes"):
        if type(spec[key]) is not int or spec[key] < (0 if key == "state_bytes" else 1):
            raise ValueError("invalid model geometry")
    rows = (work.context + 255) // 256 * 256
    kv = rows * spec["kv_bytes"] * work.concurrency
    recurrent = spec["state_bytes"] * work.concurrency
    weights = spec["max_bytes"]
    # An explicit allowance, not an allocator measurement. It includes logits,
    # kernel scratch, graph pools and model-independent service overhead.
    workspace = max(512 * MiB, weights // 8) + work.prefill * 256 * 1024 + 16 * MiB * work.concurrency
    # Startup includes short-lived kernel preparation. The first Linux
    # sample exceeded the steady estimate by 1,343,660,288 group-RSS bytes.
    # Round up to 1.5 GiB and budget at least a second mapped weight file.
    # This is a planning allowance, never a measurement of exclusive pages.
    startup = max(1536 * MiB, weights) if device == "cpu" and spec.get("engine") == "magnitude" else 0
    if spec.get("portable"):
        # The alternate worker has no Magnitude kernel search. Keep an
        # uncalibrated allowance for its hybrid-state initialization.
        startup = max(512 * MiB, weights // 4)
    required = weights + kv + recurrent + workspace + startup
    need_ram = required if device != "cuda" else weights + 512 * MiB
    need_vram = required if device == "cuda" else 0
    ram_margin = None if ram is None else ram - need_ram - work.reserve
    vram_margin = None
    if device == "cuda" and vram is not None:
        vram_margin = vram - need_vram - max(256 * MiB, work.reserve // 2)
    # Magnitude's resource_limits rejects explicit launch sizes above
    # these backend bounds before worker readiness, even with ample RAM.
    prefill_limit = None
    if spec.get("engine") == "magnitude":
        prefill_limit = 512 if device == "cpu" else 4096
    reasons, unknown = [], []
    if prefill_limit is not None and work.prefill > prefill_limit:
        reasons.append(f"Magnitude {device.upper()} accepts at most {prefill_limit} prefill tokens")
    if work.context > spec["context"]:
        reasons.append("context exceeds the model limit")
    if ram_margin is None:
        unknown.append("available RAM unavailable")
    elif ram_margin < 0:
        reasons.append("RAM or host reserve exceeded")
    elif (device == "cpu" and spec.get("engine") == "magnitude"
          and spec.get("sha256") == CATALOG["qwen35-08b"]["sha256"]
          and ram_margin < 256 * MiB and platform.system() == "Darwin"):
        # Launches and refusals overlapped at 38–182 MiB of apparent margin
        # on small Apple Silicon hosts. This uncertainty is not an additional
        # allocation. Keep it out of the byte total and the portable path.
        unknown.append(MAC_MARGIN_REASON)
    if device == "cuda":
        if vram_margin is None:
            unknown.append("available VRAM unavailable")
        elif vram_margin < 0:
            reasons.append("VRAM or display reserve exceeded")
    if type(partial_bytes) is not int or not 0 <= partial_bytes <= weights:
        raise ValueError("invalid partial file size")
    additional = weights - partial_bytes
    disk_margin = None if disk is None else disk - additional
    if disk_margin is not None and disk_margin < 0:
        reasons.append("insufficient disk space")
    return {"kind": "estimate", "device": device, "workload": asdict(work),
            "fit": "over-budget" if reasons else "unknown" if unknown else "likely",
            "reasons": reasons + unknown, "weights": weights, "kv": kv, "recurrent": recurrent,
            "workspace": workspace + startup, "startup_allowance": startup,
            "ram_without_startup_allowance": need_ram - startup,
            "ram_needed": need_ram, "vram_needed": need_vram,
            "engine_prefill_limit": prefill_limit,
            "ram_margin": ram_margin, "vram_margin": vram_margin, "disk_margin": disk_margin,
            "ram_available": ram, "vram_available": vram, "disk_available": disk,
            "disk_needed": additional if disk is not None else 0, "partial_bytes": partial_bytes,
            "calibration": None, "speed_prediction": None,
            "assumptions": ("Dense 16-bit KV, 256-token rounding, no reuse or paging. Scratch is estimated."
                            + (" Portable CPU startup allowance is uncalibrated." if spec.get("portable")
                               else " CPU startup allowance included in workspace, based on one Linux study."
                               if startup else ""))}


def local_plan(spec, work, device, home, ram=None, vram=None, download=False, *, partial_bytes=0, read_memory=True):
    if read_memory and ram is None:
        ram = available_ram()
    if read_memory and vram is None and device == "cuda":
        vram = (gpu_info() or {}).get("free")
    free = shutil.disk_usage(home).free if download else None
    result = estimate(spec, work, ram, vram, device, free, partial_bytes=partial_bytes)
    result["estimated_slot_limit"] = result["estimated_context_limit"] = None
    if ram is None or (device == "cuda" and vram is None) or MAC_MARGIN_REASON in result["reasons"]:
        return result

    # Each limit varies just one input. Storage is a separate constraint.
    # Holding prefill fixed keeps both searches monotone across KV page steps.
    def fits(**changes):
        other = replace(work, **changes)
        return estimate(spec, other, ram, vram, device)["fit"] == "likely"

    result["estimated_slot_limit"] = _largest(1, 32, lambda n: fits(concurrency=n))
    result["estimated_context_limit"] = _largest(
        max(128, work.prefill), min(1 << 20, spec["context"]), lambda n: fits(context=n))
    return result
