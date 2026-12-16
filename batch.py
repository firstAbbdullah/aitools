"""Batches and kept previews: working files that live on disk, not in memory.

A batch collects the outputs of one tool run over several files (or several runs with the same settings): each
output is written to the batch folder as soon as it is made, and the whole batch downloads as one organised ZIP
(numbered files plus a list of what was done, failures included) built on disk and streamed. A kept preview is
the file an export would give, made once for the preview dialog: its later pages are read from it instead of
making the file again for every scroll.

Both live in tempfiles caches, so they expire, are capped in size and are swept like every other working file.
Each one belongs to whoever made it (the user id, or 0 for a visitor) and is found only with its random token."""
from __future__ import annotations

import csv
import io
import json
import re
import secrets
import threading
import time
import zipfile
from pathlib import Path

import safety
import storage
import tempfiles

BATCH_DIR = storage.DATA_DIR / "cache" / "batch"
PREVIEW_DIR = storage.DATA_DIR / "cache" / "previews"
BATCH_TTL = 3 * 3600
PREVIEW_TTL = 30 * 60
MAX_ITEMS = 60
MAX_BATCH_BYTES = 400 * 1024 * 1024
TOKEN = re.compile(r"[0-9a-f]{32}")
STORED = (".pdf", ".xlsx", ".csv", ".pptx", ".txt", ".zip", ".docx")  # already compressed formats are stored as is
_lock = threading.Lock()


class BatchError(ValueError):
    pass


def _batches() -> tempfiles.Cache:
    return tempfiles.register("batch", BATCH_DIR, BATCH_TTL, 1024 * 1024 * 1024, ("json",))


def _previews() -> tempfiles.Cache:
    return tempfiles.register("previews", PREVIEW_DIR, PREVIEW_TTL, 300 * 1024 * 1024, ("json",))


def _path(folder: Path, token: str, suffix: str) -> Path:
    if not TOKEN.fullmatch(token or "") or not re.fullmatch(r"[a-z0-9]{1,12}", suffix):
        raise BatchError("انتهت صلاحية هذه الدفعة؛ ابدأ من جديد.")
    path = safety.contained(folder, folder / f"{token}.{suffix}")
    if not path:
        raise BatchError("طلب غير صالح")
    return path


def _owner(uid) -> int:
    return int(uid or 0)


def _clean(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(name or "")).strip(" .")
    return re.sub(r"\s+", " ", name)[:120] or "ملف"


# ---------- batches ----------

def _meta(token: str, uid) -> dict:
    path = _path(BATCH_DIR, token, "json")
    try:
        meta = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        raise BatchError("انتهت صلاحية هذه الدفعة؛ ابدأ من جديد.")
    if meta.get("owner") != _owner(uid):
        raise BatchError("انتهت صلاحية هذه الدفعة؛ ابدأ من جديد.")
    return meta


def _write_meta(token: str, meta: dict) -> None:
    tempfiles.write_atomic(_path(BATCH_DIR, token, "json"), json.dumps(meta, ensure_ascii=False))


def create(uid, tool_id: str, tool_name: str, title: str = "") -> dict:
    tempfiles.sweep(_batches())
    token = secrets.token_hex(16)
    meta = {"owner": _owner(uid), "tool_id": tool_id, "tool_name": tool_name, "title": _clean(title or tool_name),
            "created": time.time(), "items": [], "notes": [], "bytes": 0}
    _write_meta(token, meta)
    return {"token": token, "max_items": MAX_ITEMS}


def add(token: str, uid, filename: str, content: bytes, source: str = "", facts: list | None = None,
        suffix: str = "") -> dict:
    """Keep one output in the batch, named after the file it was made from (`source`) plus `suffix`."""
    with _lock:
        meta = _meta(token, uid)
        if len(meta["items"]) >= MAX_ITEMS:
            raise BatchError(f"الحد الأقصى {MAX_ITEMS} ملفًا في الدفعة الواحدة؛ نزّل هذه الدفعة وابدأ أخرى.")
        if meta["bytes"] + len(content) > MAX_BATCH_BYTES:
            raise BatchError("حجم الدفعة تجاوز الحد المسموح؛ نزّل ما جُهّز منها ثم ابدأ دفعة جديدة.")
        i = len(meta["items"]) + 1
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
        ext = ext if re.fullmatch(r"[a-z0-9]{1,5}", ext) else "bin"
        tempfiles.write_atomic(_path(BATCH_DIR, token, f"f{i}{ext}"), content)
        stem = source.rsplit(".", 1)[0] if source else filename.rsplit(".", 1)[0]
        item = {"i": i, "name": _clean(f"{stem}{suffix}" if source else stem), "ext": ext, "size": len(content),
                "source": _clean(source) if source else "", "facts": [list(map(str, f))[:2] for f in (facts or [])][:6]}
        meta["items"].append(item)
        meta["bytes"] += len(content)
        meta.pop("zip", None)  # the ZIP no longer matches
        _write_meta(token, meta)
    return item


def note(token: str, uid, source: str, message: str) -> None:
    """Remember a file of the batch that could not be processed, for the list inside the ZIP."""
    with _lock:
        meta = _meta(token, uid)
        if len(meta["notes"]) < MAX_ITEMS * 2:
            meta["notes"].append({"source": _clean(source), "message": str(message or "")[:300]})
            meta.pop("zip", None)
            _write_meta(token, meta)


def info(token: str, uid) -> dict:
    meta = _meta(token, uid)
    return {"token": token, "title": meta["title"], "tool_id": meta["tool_id"], "items": meta["items"],
            "notes": meta["notes"], "bytes": meta["bytes"]}


def _arcnames(items: list[dict]) -> list[str]:
    width = max(2, len(str(len(items))))
    used, out = set(), []
    for it in items:
        base = f"{it['i']:0{width}d} - {it['name']}"
        name, k = f"{base}.{it['ext']}", 2
        while name in used:
            name, k = f"{base} ({k}).{it['ext']}", k + 1
        used.add(name)
        out.append(name)
    return out


def _manifest(meta: dict, names: list[str]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["الرقم", "الملف الناتج", "الملف الأصلي", "الحجم (ك.ب)", "تفاصيل", "الحالة"])
    for it, name in zip(meta["items"], names):
        details = " · ".join(f"{k}: {v}" for k, v in it.get("facts") or [])
        w.writerow([it["i"], name, it.get("source", ""), max(1, round(it["size"] / 1024)), details, "تم"])
    for n in meta["notes"]:
        w.writerow(["—", "", n["source"], "", n["message"], "تعذّرت المعالجة"])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM: Excel opens the Arabic text correctly


def zip_path(token: str, uid) -> tuple[Path, str]:
    """The batch as one ZIP on disk (made once, reused until the batch changes) and its download name."""
    with _lock:
        meta = _meta(token, uid)
        if not meta["items"]:
            raise BatchError("لا توجد ملفات جاهزة في هذه الدفعة بعد.")
        out = _path(BATCH_DIR, token, "zip")
        name = f"{meta['title']} - {len(meta['items'])} ملفات {time.strftime('%Y-%m-%d %H.%M')}.zip"
        if meta.get("zip") and out.is_file():
            return out, name
        tmp = out.with_name(f".{out.name}.{secrets.token_hex(4)}.part")
        try:  # written next to the target and renamed: a failed or aborted build leaves nothing behind
            names = _arcnames(meta["items"])
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
                for it, arc in zip(meta["items"], names):
                    src = _path(BATCH_DIR, token, f"f{it['i']}{it['ext']}")
                    kind = zipfile.ZIP_STORED if f".{it['ext']}" in STORED and it["ext"] != "csv" else zipfile.ZIP_DEFLATED
                    zf.write(src, arc, compress_type=kind)  # read from disk in chunks, never whole in memory
                zf.writestr("قائمة الملفات.csv", _manifest(meta, names))
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
        meta["zip"] = True
        _write_meta(token, meta)
    return out, name


def remove(token: str, uid) -> None:
    _meta(token, uid)
    tempfiles.remove_job(_batches(), token)


# ---------- kept previews ----------

def keep_preview(uid, content: bytes, ext: str, filename: str, summary: dict | None) -> str:
    tempfiles.sweep(_previews())
    token = secrets.token_hex(16)
    ext = ext if re.fullmatch(r"[a-z0-9]{1,5}", ext or "") else "bin"
    tempfiles.write_atomic(_path(PREVIEW_DIR, token, ext), content)
    tempfiles.write_atomic(_path(PREVIEW_DIR, token, "json"), json.dumps(
        {"owner": _owner(uid), "ext": ext, "filename": filename, "summary": summary}, ensure_ascii=False))
    return token


def preview_file(token: str, uid) -> tuple[Path, dict]:
    try:
        meta = json.loads(_path(PREVIEW_DIR, token, "json").read_text("utf-8"))
    except (OSError, ValueError):
        raise BatchError("انتهت صلاحية المعاينة؛ افتحها من جديد.")
    path = _path(PREVIEW_DIR, token, meta.get("ext", "bin"))
    if meta.get("owner") != _owner(uid) or not path.is_file():
        raise BatchError("انتهت صلاحية المعاينة؛ افتحها من جديد.")
    path.touch()  # in use: keeps the sweep away while it is being read
    return path, meta
