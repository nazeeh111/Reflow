"""Resolve binary-only vLLM CPU renderer requirements without installing any packages."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from reflow.models import digest
from reflow.protocols import require

# Upstream CPU releases, checked against GitHub release asset digests.
WHEELS = {
    "vllm": ("https://github.com/vllm-project/vllm/releases/download/v0.31.0/vllm-0.31.0+cpu-cp38-abi3-manylinux_2_39_x86_64.whl",
             "d1eb6f3b6e548cfe372ecc4c85d0d2aa6986f183a2bfcfccdff93549b5463227"),
    "triton": ("https://github.com/triton-lang/triton-cpu/releases/download/v3.8.0/triton-3.8.0+cpu-cp312-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
               "693f657501e6d791e889d5fd880d3b84a9bf4d8f3087dbb685534bb8533361fa"),
}
TORCH = {"torch", "torchaudio", "torchvision", "torchcodec"}


def fetched_hash(source):
    # Some wheel indexes omit hashes on their metadata-only responses.
    # Download a candidate for inspection. Installation is a separate job.
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([sys.executable, "-m", "pip", "--isolated", "download", "--no-deps",
                        "--disable-pip-version-check", "--only-binary=:all:", "--no-index",
                        "--dest", folder, source], check=True)
        [wheel] = Path(folder).glob("*.whl")
        return digest(wheel)


def torch_url(source):
    url = urlsplit(source)
    require(url.scheme == "https" and not url.query and not url.fragment
            and url.netloc in {"download.pytorch.org", "download-r2.pytorch.org"}
            and re.fullmatch(r"/whl/(cpu/)?[a-zA-Z0-9%._+-]+\.whl", url.path),
            "unexpected CPU source")
    return source


def torch_wheels(report):
    result = {}
    for p in report["install"]:
        name = p["metadata"]["name"].lower()
        require(name in TORCH and name not in result and p["metadata"]["version"].endswith("+cpu"),
                "unexpected CPU requirement")
        result[name] = torch_url(urlsplit(p["download_info"]["url"])._replace(fragment="").geturl())
    require(result.keys() == TORCH, "incomplete CPU resolution")
    return [result[k] for k in sorted(result)]


def lock(report):
    resolved = {}
    for package in report["install"]:
        info = package["download_info"]
        name = re.sub(r"[-_.]+", "-", package["metadata"]["name"].lower())
        version = package["metadata"]["version"]
        sha = info["archive_info"].get("hashes", {}).get("sha256")
        url = urlsplit(info["url"])
        require(re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", name) and name not in resolved
                and not name.startswith("nvidia-") and re.fullmatch("[0-9A-Za-z+_.-]+", version)
                and (sha is None or re.fullmatch("[a-f0-9]{64}", sha)), "invalid or duplicate requirement")
        require(url.scheme == "https" and not url.query and url.path.endswith(".whl")
                and not url.username and not url.password, "wheel URL required")
        source = url._replace(fragment="").geturl()
        if name in WHEELS:
            require(unquote(source) == WHEELS[name][0], "unexpected upstream release")
            sha = sha or fetched_hash(source)
            require(sha == WHEELS[name][1], "unexpected upstream hash")
            spec = f"{name} @ {source}"
        elif name in TORCH:
            spec = f"{name} @ {torch_url(source)}"
            sha = sha or fetched_hash(source)
        else:
            require(url.netloc == "files.pythonhosted.org" and sha, f"registry or digest unavailable for {name}")
            spec = f"{name}=={version}"
        if name in TORCH:
            require(version.endswith("+cpu"), "CPU distribution required")
        resolved[name] = f"{spec} --hash=sha256:{sha}"
    require({"vllm", "torch", "transformers", "tokenizers"} <= resolved.keys(), "missing renderer requirements")
    return [resolved[key] for key in sorted(resolved)]


if __name__ == "__main__":
    report = Path("renderer-plan.json")
    wheel, sha = WHEELS["vllm"]
    # Restrict the PyTorch index to CPU builds of the four related packages.
    # Resolve unrelated names exclusively on PyPI, even if mirrored elsewhere.
    base = [sys.executable, "-m", "pip", "--isolated", "install", "--dry-run",
            "--disable-pip-version-check", "--ignore-installed", "--only-binary=:all:",
            "--report", str(report)]
    subprocess.run([*base, "--no-deps", "--index-url", "https://download.pytorch.org/whl/cpu",
                    "torch==2.13.0+cpu", "torchvision==0.28.0+cpu",
                    "torchcodec==1.0.0+cpu", "torchaudio==2.11.1+cpu"], check=True)
    urls = torch_wheels(json.loads(report.read_bytes()))
    subprocess.run([*base, wheel + "#sha256=" + sha, *urls, "transformers==5.10.4", "tokenizers==0.22.2",
                    "jinja2==3.1.6"], check=True)
    for item in lock(json.loads(report.read_bytes())):
        print("RENDERER-LOCK", item)
