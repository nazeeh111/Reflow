"""Resolve binary-only vLLM CPU renderer requirements without installing any packages."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from reflow.protocols import require

# Upstream CPU releases, checked against GitHub release asset digests.
WHEELS = {
    "vllm": ("https://github.com/vllm-project/vllm/releases/download/v0.31.0/vllm-0.31.0+cpu-cp38-abi3-manylinux_2_39_x86_64.whl",
             "d1eb6f3b6e548cfe372ecc4c85d0d2aa6986f183a2bfcfccdff93549b5463227"),
    "triton": ("https://github.com/triton-lang/triton-cpu/releases/download/v3.8.0/triton-3.8.0+cpu-cp312-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
               "693f657501e6d791e889d5fd880d3b84a9bf4d8f3087dbb685534bb8533361fa"),
}
TORCH = {"torch", "torchaudio", "torchvision", "torchcodec"}


def lock(report):
    resolved = {}
    for package in report["install"]:
        info = package["download_info"]
        name = re.sub(r"[-_.]+", "-", package["metadata"]["name"].lower())
        version = package["metadata"]["version"]
        sha = info["archive_info"]["hashes"]["sha256"]
        url = urlsplit(info["url"])
        require(re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", name) and name not in resolved
                and not name.startswith("nvidia-") and re.fullmatch("[0-9A-Za-z+_.-]+", version)
                and re.fullmatch("[a-f0-9]{64}", sha), "invalid or duplicate requirement")
        require(url.scheme == "https" and not url.query and url.path.endswith(".whl")
                and not url.username and not url.password, "wheel URL required")
        source = url._replace(fragment="").geturl()
        if name in WHEELS:
            require((unquote(source), sha) == WHEELS[name], "unexpected upstream release")
            spec = f"{name} @ {source}"
        elif name in TORCH and url.netloc in {"download.pytorch.org", "download-r2.pytorch.org"}:
            require(re.fullmatch(r"/whl/(cpu/)?[a-zA-Z0-9%._+-]+\.whl", url.path), "unexpected CPU source")
            spec = f"{name} @ {source}"
        else:
            require(url.netloc == "files.pythonhosted.org", "unexpected registry")
            spec = f"{name}=={version}"
        if name in TORCH - {"torchcodec"}:
            require(version.endswith("+cpu"), "CPU distribution required")
        resolved[name] = f"{spec} --hash=sha256:{sha}"
    require({"vllm", "torch", "transformers", "tokenizers"} <= resolved.keys(), "missing renderer requirements")
    return [resolved[key] for key in sorted(resolved)]


if __name__ == "__main__":
    report = Path("renderer-plan.json")
    wheel, sha = WHEELS["vllm"]
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "install",
                    "--dry-run", "--disable-pip-version-check", "--ignore-installed",
                    "--only-binary=:all:", "--report", str(report),
                    "--extra-index-url", "https://download.pytorch.org/whl/cpu",
                    wheel + "#sha256=" + sha, "torch==2.13.0+cpu", "transformers==5.10.4",
                    "tokenizers==0.22.2"], check=True)
    for item in lock(json.loads(report.read_bytes())):
        print("RENDERER-LOCK", item)
