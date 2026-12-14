"""Data-only model store. No repository imports, custom code or auto-discovery."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import stat
import struct
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

MiB = 1 << 20
GiB = 1 << 30
MAX_BYTES = 512 * GiB
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
HEX = re.compile("[0-9a-f]{64}")
LICENSE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+_-]{0,79}")
ALLOWED = {"qwen3", "llama", "qwen35"}
# GGML type IDs mapped to (elements, bytes) per block including scales.
# See ggml-common.h at the pinned llama.cpp revision. Reject unknown layouts.
BLOCKS = {
    0: (1, 4), 1: (1, 2), 2: (32, 18), 3: (32, 20),
    6: (32, 22), 7: (32, 24), 8: (32, 34), 9: (32, 36),
    10: (256, 84), 11: (256, 110), 12: (256, 144), 13: (256, 176),
    14: (256, 210), 30: (1, 2),
}
# Upper download bounds. The content digest is authoritative.
CATALOG = {
    "qwen35-08b": {
        "architecture": "qwen35", "license": "Apache-2.0", "max_bytes": 540_000_000,
        "context": 262144, "kv_bytes": 12288, "state_bytes": 64 * MiB,
        "url": "https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q4_K_M.gguf",
        "sha256": "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517",
        "quantization": "Q4_K_M", "engine": "magnitude",
    },
    "qwen3-06b": {
        "architecture": "qwen3", "license": "Apache-2.0", "max_bytes": 640_000_000,
        "context": 40960, "kv_bytes": 114688, "state_bytes": 0,
        "url": "https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q8_0.gguf",
        "sha256": "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031",
        "quantization": "Q8_0", "engine": "llama",
    },
    "qwen35-2b": {
        "architecture": "qwen35", "license": "Apache-2.0", "max_bytes": 1_300_000_000,
        "context": 262144, "kv_bytes": 12288, "state_bytes": 64 * MiB,
        "url": "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf",
        "sha256": "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
        "quantization": "Q4_K_M", "engine": "magnitude",
    },
    "qwen35-4b": {
        "architecture": "qwen35", "license": "Apache-2.0", "max_bytes": 2_800_000_000,
        "context": 262144, "kv_bytes": 32768, "state_bytes": 96 * MiB,
        "url": "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf",
        "sha256": "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4",
        "quantization": "Q4_K_M", "engine": "magnitude",
    },
}


def _redirected(info):
    # Windows directory junctions can have ordinary directory mode bits.
    return os.name=="nt" and getattr(info,"st_reparse_tag",0) in (
        stat.IO_REPARSE_TAG_MOUNT_POINT,stat.IO_REPARSE_TAG_SYMLINK)


def private_dir(path):
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if _redirected(info) or not stat.S_ISDIR(info.st_mode) or (os.name == "posix" and
            (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise ValueError("use a private, unlinked directory owned by this user (0700 on POSIX)")
    return path


def regular(path):
    info = path.lstat()
    if _redirected(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("expected a regular file without links")
    return info


def store_json(path, data):
    atomic_write(path, (json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


def atomic_write(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def token(home):
    path = private_dir(home) / "server.key"
    if not path.exists():
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(secrets.token_hex(32) + "\n")
        except FileExistsError:
            pass
    info = regular(path)
    if info.st_size > 128 or (os.name == "posix" and info.st_mode & 0o077):
        raise ValueError("insecure server.key permissions or size")
    key = path.read_text("ascii").strip()
    if not HEX.fullmatch(key):
        raise ValueError("invalid server.key")
    return key


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _read(f, n):
    if n < 0 or n > 32 * MiB:
        raise ValueError("invalid GGUF field length")
    data = f.read(n)
    if len(data) != n:
        raise ValueError("truncated GGUF")
    return data


def _number(f, fmt):
    return struct.unpack("<" + fmt, _read(f, struct.calcsize("<" + fmt)))[0]


def _text(f, limit):
    n = _number(f, "Q")
    if n > limit:
        raise ValueError("oversized GGUF text field")
    return _read(f, n).decode("utf-8", "strict")


def _skip(f, n, length):
    if n > length - f.tell():
        raise ValueError("truncated GGUF array")
    f.seek(n, 1)


def _gguf_directory(path, allowed):
    """Read bounded scalar metadata and tensor directory, never evaluate templates."""
    size = regular(path).st_size
    if size > MAX_BYTES:
        raise ValueError("model too large")
    with path.open("rb") as f:
        if _read(f, 4) != b"GGUF" or _number(f, "I") != 3:
            raise ValueError("only single-file GGUF v3 weights are accepted")
        tensors, count = _number(f, "Q"), _number(f, "Q")
        if not 0 < tensors <= 200000 or not 0 < count <= 8192:
            raise ValueError("invalid GGUF header")
        meta = {}
        formats = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f",
                   7: "?", 10: "Q", 11: "q", 12: "d"}
        elements = 0
        for _ in range(count):
            key, kind = _text(f, 512), _number(f, "I")
            if key in meta or f.tell() > 128 * MiB:
                raise ValueError("duplicate or excessive GGUF metadata")
            if any(x in key.lower() for x in ("auto_map", "remote_code", "custom_code", "python_module")):
                raise ValueError("model-supplied code is prohibited")
            if kind in formats:
                meta[key] = _number(f, formats[kind])
            elif kind == 8:
                if key in ("general.architecture", "general.license"):
                    meta[key] = _text(f, 256)
                else:
                    _skip(f, _number(f, "Q"), size)
                    meta[key] = None
            elif kind == 9:
                elem, n = _number(f, "I"), _number(f, "Q")
                elements += n
                if elements > 4_000_000:
                    raise ValueError("oversized GGUF arrays")
                if elem in formats:
                    _skip(f, n * struct.calcsize("<" + formats[elem]), size)
                elif elem == 8:
                    for _ in range(n):
                        _skip(f, _number(f, "Q"), size)
                else:
                    raise ValueError("unknown GGUF array type")
                meta[key] = None
            else:
                raise ValueError("unknown GGUF value type")
        arch = meta.get("general.architecture")
        if arch not in allowed or meta.get("split.count", 1) != 1:
            raise ValueError("unsupported model architecture or sharded model")
        extents, names = [], set()
        for _ in range(tensors):
            name, dims = _text(f, 512), _number(f, "I")
            if not name or name in names or not 1 <= dims <= 4:
                raise ValueError("invalid GGUF tensor")
            names.add(name)
            shape = [_number(f, "Q") for _ in range(dims)]
            if any(not 0 < n <= 1 << 32 for n in shape):
                raise ValueError("invalid tensor dimension")
            kind, offset = _number(f, "I"), _number(f, "Q")
            if kind not in BLOCKS:
                raise ValueError(f"unsupported GGML tensor encoding {kind}")
            block, width = BLOCKS[kind]
            if shape[0] % block:
                raise ValueError("incomplete quantization block")
            extents.append((offset, offset + math.prod(shape) // block * width))
        align = meta.get("general.alignment", 32)
        if type(align) is not int or not 1 <= align <= 4096 or align & (align - 1):
            raise ValueError("invalid tensor alignment")
        start = (f.tell() + align - 1) // align * align
        previous = 0
        for begin, end in sorted(extents):
            if begin % align or begin < previous or start + end > size:
                raise ValueError("misaligned, overlapping or truncated tensor")
            previous = end
    return size, meta, names


def inspect_gguf(path):
    """Accept only the model families supported by the application."""
    size, meta, _ = _gguf_directory(path, ALLOWED)
    arch = meta["general.architecture"]

    def field(key, default=None, maximum=1 << 20):
        value = meta.get(arch + "." + key, default)
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError("missing or invalid model geometry " + key)
        return value

    layers = field("block_count", maximum=1024)
    heads = field("attention.head_count")
    kv_heads = field("attention.head_count_kv", heads)
    if kv_heads > heads:
        raise ValueError("invalid attention dimensions")
    dim = field("embedding_length") // heads
    key = field("attention.key_length", dim)
    value = field("attention.value_length", key)
    # For hybrid families without a catalog pin use a dense-equivalent upper
    # estimate and a separate recurrent allowance. The engine settles actual fit.
    return dict(architecture=arch, context=field("context_length", maximum=1 << 26),
                kv_bytes=layers * kv_heads * (key + value) * 2,
                state_bytes=0 if arch != "qwen35" else layers * 32 * MiB,
                max_bytes=size, declared_license=meta.get("general.license"),
                file_type=meta.get("general.file_type"), engine="llama" if arch == "qwen3" else "magnitude")


def check_source(url):
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.username is not None or parts.password is not None
            or parts.port not in (None, 443) or not (host == "huggingface.co"
            or host.endswith(".huggingface.co") or host.endswith(".hf.co"))):
        raise ValueError("download must stay on Hugging Face HTTPS hosts")
    return url


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, check_source(newurl))


def fetch_part(path, spec, opener=None):
    offset = regular(path).st_size if path.exists() else 0
    limit = spec["max_bytes"]
    if offset and digest(path) == spec["sha256"] and offset <= limit:
        return
    if offset > limit:
        raise ValueError("partial download exceeds maximum length")
    if offset == limit:
        # A full-sized partial with a bad digest cannot be resumed. Wait
        # for a valid replacement response before truncating the staging file.
        offset = 0
    req = urllib.request.Request(check_source(spec["url"]), headers={"Accept-Encoding": "identity"})
    if offset:
        req.add_header("Range", f"bytes={offset}-")
    opener = opener or urllib.request.build_opener(Redirect())
    try:
        response = opener.open(req, timeout=30)
    except urllib.error.HTTPError as exc:
        if not offset or exc.code != 416:
            raise
        response = exc
    if offset and response.status == 416:
        # A catalog size is an upper bound. A stopped transfer can already
        # contain all the bytes the server has, but fail the local digest.
        with response:
            check_source(response.geturl())
            size = re.fullmatch(r"bytes \*/([0-9]+)", (response.headers or {}).get("Content-Range", ""))
            if not size or not 0 < int(size[1]) <= offset:
                raise ValueError("server did not confirm the end of the staged download")
        # Restart just once, from the pinned origin. Do not truncate the
        # staging file before receiving valid replacement headers.
        req = urllib.request.Request(check_source(spec["url"]), headers={"Accept-Encoding": "identity"})
        response = opener.open(req, timeout=30)
        offset = 0
    with response:
        check_source(response.geturl())
        if response.headers.get("Content-Encoding", "identity") != "identity":
            raise ValueError("cannot resume a compressed representation")
        if response.status == 206:
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
            if not match:
                raise ValueError("missing or invalid Content-Range")
            start, end, total = map(int, match.groups())
            if start != offset or end < start or end >= total or total > limit:
                raise ValueError("mismatched range or length")
            expected = end + 1
        elif response.status == 200:
            offset = 0
            total = expected = int(response.headers.get("Content-Length", 0))
        else:
            raise ValueError(f"unexpected status {response.status}")
        if expected > limit or expected < 0:
            raise ValueError("download too large")
        if path.is_symlink():
            raise ValueError("refusing link")
        with path.open("ab" if offset else "wb") as out:
            while block := response.read(MiB):
                if out.tell() + len(block) > (expected or limit):
                    raise ValueError("response exceeded its declared length")
                out.write(block)
            if (expected and out.tell() != expected) or (total and out.tell() != total):
                raise EOFError("download interrupted, run the same command to resume")
    if digest(path) != spec["sha256"]:
        path.unlink()
        raise ValueError("SHA-256 mismatch, discarded corrupt transfer")


class Library:
    def __init__(self, home):
        self.root = private_dir(private_dir(home) / "models")

    def _dir(self, name):
        if not isinstance(name, str) or not SLUG.fullmatch(name):
            raise ValueError("invalid local model name")
        return private_dir(self.root / name)

    @contextmanager
    def _lock(self, directory):
        path = directory / "install.lock"
        if path.is_symlink():
            raise ValueError("refusing linked lock")
        # Use a stable inode. The OS unlocks it after an abrupt exit.
        with path.open("a+b") as lock:
            regular(path)
            try:
                if os.name == "nt":
                    import msvcrt
                    if not lock.tell():
                        lock.write(b"0")
                        lock.flush()
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("model install in progress or storage lock unavailable") from exc
            yield

    def install(self, name, license_id, sha256, source=None, opener=None):
        if not LICENSE.fullmatch(license_id) or not HEX.fullmatch(sha256):
            raise ValueError("provide a license ID and lowercase publisher SHA-256")
        spec = CATALOG.get(name)
        if spec and (sha256 != spec["sha256"] or license_id != spec["license"]):
            raise ValueError("catalog identity mismatch")
        directory = self._dir(name)
        with self._lock(directory):
            dest = directory / "model.gguf"
            if dest.exists():
                current = self.load(name)
                if current["sha256"] != sha256 or current["license"] != license_id:
                    raise ValueError("name is already in use")
                return current
            part = directory / (sha256 + ".part")
            if source is None:
                if not spec:
                    raise ValueError("download requires a catalog entry")
                fetch_part(part, spec, opener)
            else:
                source = Path(source)
                if source.suffix.lower() != ".gguf" or regular(source).st_size > MAX_BYTES:
                    raise ValueError("choose one local .gguf file")
                if part.is_symlink():
                    raise ValueError("refusing link")
                if part.exists():
                    regular(part)
                with source.open("rb") as inp, part.open("wb") as out:
                    while block := inp.read(4 * MiB):
                        if out.tell() + len(block) > MAX_BYTES:
                            raise ValueError("model too large")
                        out.write(block)
            try:
                if digest(part) != sha256:
                    raise ValueError("SHA-256 mismatch")
                info = inspect_gguf(part)
                declared = info["declared_license"]
                if declared and declared.lower() != license_id.lower():
                    raise ValueError("license differs from GGUF metadata")
                if spec:
                    if info["architecture"] != spec["architecture"]:
                        raise ValueError("unexpected architecture")
                    info.update(spec, max_bytes=part.stat().st_size)
                info.update(name=name, sha256=sha256, license=license_id)
                store_json(directory / "model.json", info)
                os.replace(part, dest)
            finally:
                part.unlink(missing_ok=True)
        return info

    def load(self, name):
        directory = self._dir(name)
        path = directory / "model.gguf"
        record = directory / "model.json"
        if regular(record).st_size > 16384:
            raise ValueError("invalid model record")
        info = json.loads(record.read_bytes())
        if (info["name"] != name or regular(path).st_size != info["max_bytes"]
                or digest(path) != info["sha256"]):
            raise ValueError("stored model failed verification")
        if name in CATALOG and info["sha256"] != CATALOG[name]["sha256"]:
            raise ValueError("catalog pin changed")
        current = inspect_gguf(path)
        if name in CATALOG:
            current.update(CATALOG[name], max_bytes=path.stat().st_size)
        if any(info.get(k) != v for k, v in current.items()):
            raise ValueError("stored model geometry or runtime does not match weights")
        return info

    def staged(self, name):
        spec = CATALOG[name]
        part = self._dir(name) / (spec["sha256"] + ".part")
        if part.is_symlink():
            raise ValueError("refusing linked partial")
        if not part.exists():
            return 0
        stat = regular(part)
        if stat.st_size > spec["max_bytes"]:
            raise ValueError("partial download exceeds maximum length")
        # If the server ignores Range, the full file will replace this one.
        # On filesystems exposing block counts allow for a sparse partial.
        return min(stat.st_size, stat.st_blocks*512) if hasattr(stat, "st_blocks") else stat.st_size

    def path(self, name):
        return self._dir(name) / "model.gguf"
