"""Working files of the tools (uploaded sources, previews, prepared outputs) and how they are kept tidy.

Each tool keeps its files in DATA_DIR/cache/<tool>, named "<token>.<suffix>". All files of one token form one
job: they expire together (by the newest file, since every use touches what it reads), are evicted together
when a cache grows past its size cap, and are removed together if a job is left half-written. Writes go to a
hidden ".part" file first and are renamed into place, so a reader never sees a half-written file and a crash
leaves only a ".part" file that the next sweep deletes.
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("platform.tempfiles")

PART_TTL = 10 * 60          # a ".part" file older than this was left by a crash or an aborted write
ORPHAN_GRACE = 2 * 60       # a job missing its main files is only removed once it is older than this
SWEEP_EVERY = 15 * 60       # the background sweep; uploads also sweep their own cache before writing


@dataclass(frozen=True)
class Cache:
    name: str
    path: Path
    ttl: int
    max_bytes: int
    required: tuple[str, ...] = ("json",)  # suffixes every complete job has


_caches: dict[str, Cache] = {}
_sweep_lock = threading.Lock()


def register(name: str, path: Path, ttl: int, max_bytes: int, required: tuple[str, ...] = ("json",)) -> Cache:
    cache = Cache(name, path, ttl, max_bytes, required)
    _caches[name] = cache
    return cache


def write_atomic(path: Path, data: bytes | str) -> None:
    """Write next to the target, then rename: the target is either the old file or the whole new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.part")
    try:
        if isinstance(data, str):
            data = data.encode("utf-8")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)  # only still there if the write or the rename failed


def remove_job(cache: Cache, token: str) -> int:
    """Delete every file of one job; returns the bytes freed."""
    freed = 0
    if not cache.path.exists():
        return 0
    for p in cache.path.glob(f"{token}.*"):
        try:
            freed += p.stat().st_size
            p.unlink()
        except OSError:
            pass
    return freed


def sweep(cache: Cache, now: float | None = None) -> dict:
    """Remove expired jobs, half-written leftovers and incomplete jobs, then the oldest jobs while the folder
    is over its size cap. Safe to run at any time, from any thread."""
    now = time.time() if now is None else now
    report = {"jobs": 0, "parts": 0, "bytes": 0}
    if not cache.path.is_dir():
        return report
    jobs: dict[str, dict] = {}
    for p in cache.path.iterdir():
        try:
            st = p.stat()
        except OSError:
            continue
        if not p.is_file():
            continue
        if p.name.startswith(".") and p.name.endswith(".part"):
            if now - st.st_mtime > PART_TTL:
                p.unlink(missing_ok=True)
                report["parts"] += 1
                report["bytes"] += st.st_size
            continue
        token, _, suffix = p.name.partition(".")
        job = jobs.setdefault(token, {"mtime": 0.0, "size": 0, "suffixes": set()})
        job["mtime"] = max(job["mtime"], st.st_mtime)
        job["size"] += st.st_size
        job["suffixes"].add(suffix)
    alive = []
    for token, job in jobs.items():
        age = now - job["mtime"]
        incomplete = any(s not in job["suffixes"] for s in cache.required) and age > ORPHAN_GRACE
        if age > cache.ttl or incomplete:
            report["bytes"] += remove_job(cache, token)
            report["jobs"] += 1
        else:
            alive.append((job["mtime"], job["size"], token))
    total = sum(size for _, size, _ in alive)
    for _, size, token in sorted(alive):  # oldest first
        if total <= cache.max_bytes:
            break
        report["bytes"] += remove_job(cache, token)
        report["jobs"] += 1
        total -= size
    if report["jobs"] or report["parts"]:
        log.info("cache %s: removed %d jobs, %d partial files, %d bytes", cache.name, report["jobs"], report["parts"], report["bytes"])
    return report


def sweep_all() -> dict:
    with _sweep_lock:
        return {name: sweep(cache) for name, cache in list(_caches.items())}


def usage() -> dict:
    """Files and bytes held by each cache (for the admin and for tests)."""
    out = {}
    for name, cache in _caches.items():
        files = [p for p in cache.path.iterdir() if p.is_file()] if cache.path.is_dir() else []
        out[name] = {"files": len(files), "bytes": sum(p.stat().st_size for p in files if p.exists())}
    return out


_started = False


def start_background(interval: int = SWEEP_EVERY) -> None:
    """Sweep once now (leftovers of a previous run) and then every `interval` seconds in a daemon thread."""
    global _started
    if _started:
        return
    _started = True

    def loop():
        while True:
            try:
                sweep_all()
            except Exception as exc:  # the sweeper must never die
                log.warning("cache sweep failed: %s", exc)
            time.sleep(interval)

    threading.Thread(target=loop, name="cache-sweeper", daemon=True).start()


def release_mupdf() -> None:
    """MuPDF keeps decoded images and fonts in a global store (up to 256 MB): empty it after a PDF job so the
    server's memory goes back down between requests."""
    try:
        import pymupdf
        pymupdf.TOOLS.store_shrink(100)
    except Exception:  # an older PyMuPDF without the call: memory is still capped by MuPDF itself
        pass
