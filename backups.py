"""Consistent SQLite backups for the admin: SQLite's online backup API (safe while the platform is in use, WAL
included), an integrity check of the copy before it is kept, and a private folder outside the upload storage
and the static files. Backups hold password hashes, so they are owner-only on disk and leave only to a
signed-in admin who re-enters the passcode."""
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import db
import safety
import storage
import uploads

log = logging.getLogger("platform.backups")
BASE = Path(__file__).parent
BACKUP_DIR = Path(os.getenv("BACKUP_DIR") or storage.DATA_DIR / "backups")
NAME_RE = re.compile(r"^platform-(\d{8})-(\d{6})-([0-9a-f]{6})\.db$")
EVERY_CHOICES = (0, 6, 12, 24, 72, 168)      # hours between automatic backups (0 = off)
KEEP_CHOICES = (3, 5, 10, 20, 30)
DEFAULT_EVERY = 24
DEFAULT_KEEP = 10
_lock = threading.Lock()
_started = False


class BackupError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _inside(path: Path, root: Path) -> bool:
    try:
        p, r = path.resolve(), root.resolve()
    except (OSError, RuntimeError):
        return True
    return p == r or p.is_relative_to(r) or r.is_relative_to(p)


def folder() -> Path:
    """The backup folder, created owner-only; refused when it overlaps the upload storage or the static files
    (anything there could one day be served or swept)."""
    for public in (uploads.STORAGE_DIR, BASE / "static", BASE / "templates"):
        if _inside(BACKUP_DIR, Path(public)):
            raise BackupError("مجلد النسخ الاحتياطية يتداخل مع مجلد الرفع أو الملفات العامة؛ اضبط BACKUP_DIR على مجلد خاص منفصل.")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(BACKUP_DIR, 0o700)
    except OSError as exc:
        log.warning("could not restrict the backup folder: %s", exc)
    return BACKUP_DIR


def settings() -> dict:
    s = storage.load_settings()
    every = s.get("backup_every_hours", int(os.getenv("BACKUP_EVERY_HOURS", DEFAULT_EVERY) or 0))
    keep = s.get("backup_keep", int(os.getenv("BACKUP_KEEP", DEFAULT_KEEP) or DEFAULT_KEEP))
    return {"every_hours": every if every in EVERY_CHOICES else DEFAULT_EVERY,
            "keep": keep if keep in KEEP_CHOICES else DEFAULT_KEEP}


def save_settings(every_hours: int, keep: int) -> dict:
    if every_hours not in EVERY_CHOICES or keep not in KEEP_CHOICES:
        raise BackupError("قيمة غير مسموحة.")
    storage.update_settings(backup_every_hours=every_hours, backup_keep=keep)
    prune(keep)
    return settings()


# ---------- checks ----------

def _integrity(path: Path, readonly_uri: bool = True) -> list[str]:
    uri = f"file:{path}?mode=ro" if readonly_uri else str(path)
    conn = sqlite3.connect(uri, uri=readonly_uri, timeout=10)
    try:
        return [r[0] for r in conn.execute("PRAGMA integrity_check(50)")]
    except sqlite3.DatabaseError as exc:  # damaged beyond what the check itself can read: a failed check
        return [f"database error: {exc}"]
    finally:
        conn.close()


def _summary(path: Path) -> dict:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        page = conn.execute("PRAGMA page_size").fetchone()[0]
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        free = conn.execute("PRAGMA freelist_count").fetchone()[0]
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    return {"tables": counts, "page_size": page, "pages": pages, "free_pages": free, "journal_mode": mode}


def check_live() -> dict:
    """PRAGMA integrity_check on the database in use (read-only connection)."""
    db.init()
    started = time.monotonic()
    result = _integrity(db.DB_PATH)
    info = _summary(db.DB_PATH)
    size = db.DB_PATH.stat().st_size
    wal = Path(str(db.DB_PATH) + "-wal")
    out = {"ok": result == ["ok"], "messages": result[:20], "size": size, "wal_size": wal.stat().st_size if wal.exists() else 0,
           "checked_at": _now().isoformat(timespec="seconds"), "seconds": round(time.monotonic() - started, 2), **info}
    storage.update_settings(last_db_check={"ok": out["ok"], "at": out["checked_at"]})
    return out


# ---------- backups ----------

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _meta_path(path: Path) -> Path:
    return path.with_suffix(".json")


def _write_meta(path: Path, meta: dict) -> None:
    tmp = _meta_path(path).with_suffix(".json.part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, _meta_path(path))


def create(kind: str = "manual") -> dict:
    """Copy the live database with SQLite's backup API, check the copy, keep it only if it is sound."""
    db.init()
    if not _lock.acquire(timeout=60):
        raise BackupError("تجري نسخة احتياطية أخرى الآن؛ حاول بعد قليل.")
    try:
        base = folder()
        now = _now()
        name = f"platform-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}.db"
        final = base / name
        part = base / f".{name}.part"
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # owner-only from the first byte
        os.close(fd)
        started = time.monotonic()
        try:
            src = sqlite3.connect(db.DB_PATH, timeout=30)
            dst = sqlite3.connect(part)
            try:
                src.backup(dst, pages=256, sleep=0.005)   # in steps: writers are never blocked for long
                dst.execute("PRAGMA journal_mode=DELETE")   # one self-contained file, no -wal beside it
                dst.commit()
            finally:
                dst.close()
                src.close()
            result = _integrity(part, readonly_uri=False)
            if result != ["ok"]:
                raise BackupError("فشل فحص سلامة النسخة: " + "؛ ".join(result[:3]))
            info = _summary(part)
            os.chmod(part, 0o600)
            os.replace(part, final)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        meta = {"name": name, "kind": kind, "created_at": now.isoformat(timespec="seconds"), "size": final.stat().st_size,
                "sha256": _sha256(final), "integrity": "ok", "seconds": round(time.monotonic() - started, 2),
                "tables": info["tables"]}
        _write_meta(final, meta)
        prune(settings()["keep"])
        log.info("database backup %s (%s, %d bytes)", name, kind, meta["size"])
        return meta
    finally:
        _lock.release()


def path_for(name: str) -> Path | None:
    """Only names we make, only inside the backup folder (resolved, no links), only existing files."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        return None
    try:
        base = folder()
    except BackupError:
        return None
    raw = base / name
    if raw.is_symlink():
        return None
    path = safety.contained(base, raw)
    return path if path and path.is_file() else None


def _read_meta(path: Path) -> dict:
    try:
        meta = json.loads(_meta_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    m = NAME_RE.match(path.name)
    when = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    return {"name": path.name, "kind": meta.get("kind", "manual"), "created_at": meta.get("created_at", when.isoformat()),
            "size": path.stat().st_size, "sha256": meta.get("sha256", ""), "integrity": meta.get("integrity", ""),
            "verified_at": meta.get("verified_at"), "tables": meta.get("tables", {}), "_order": path.stat().st_mtime_ns}


def list_all() -> list[dict]:
    try:
        base = folder()
    except BackupError:
        return []
    items = [_read_meta(p) for p in base.iterdir() if NAME_RE.match(p.name) and p.is_file() and not p.is_symlink()]
    items.sort(key=lambda m: (m["created_at"], m.pop("_order")), reverse=True)  # newest first, to the nanosecond
    return items


def verify(name: str) -> dict:
    path = path_for(name)
    if not path:
        raise FileNotFoundError(name)
    result = _integrity(path)
    meta = _read_meta(path)
    digest = _sha256(path)
    same = not meta["sha256"] or digest == meta["sha256"]
    meta.update(integrity="ok" if result == ["ok"] and same else "failed", verified_at=_now().isoformat(timespec="seconds"),
                sha256=meta["sha256"] or digest)
    _write_meta(path, meta)
    return {**meta, "messages": result[:20], "hash_ok": same}


def delete(name: str) -> bool:
    path = path_for(name)
    if not path:
        return False
    path.unlink(missing_ok=True)
    _meta_path(path).unlink(missing_ok=True)
    return True


def prune(keep: int) -> int:
    """Keep the newest `keep` backups; also clears copies left half-written by an interrupted run."""
    items = list_all()
    gone = 0
    for meta in items[keep:]:
        gone += delete(meta["name"])
    try:
        for part in folder().glob(".platform-*.part"):
            if time.time() - part.stat().st_mtime > 3600:
                part.unlink(missing_ok=True)
    except (OSError, BackupError):
        pass
    return gone


def status() -> dict:
    s = settings()
    items = list_all()
    last = items[0]["created_at"] if items else None
    nxt = None
    if s["every_hours"]:
        nxt = ((datetime.fromisoformat(last) + timedelta(hours=s["every_hours"])) if last else _now()).isoformat(timespec="seconds")
    try:
        where, problem = str(folder()), ""
    except BackupError as exc:
        where, problem = str(BACKUP_DIR), str(exc)
    return {**s, "every_choices": EVERY_CHOICES, "keep_choices": KEEP_CHOICES, "folder": where, "problem": problem,
            "last": last, "next": nxt, "backups": items, "total": sum(m["size"] for m in items),
            "last_check": storage.load_settings().get("last_db_check")}


def due() -> bool:
    every = settings()["every_hours"]
    if not every:
        return False
    items = list_all()
    if not items:
        return True
    return _now() - datetime.fromisoformat(items[0]["created_at"]) >= timedelta(hours=every)


def start_background(delay: int = 120, interval: int = 600) -> None:
    """Every few minutes: take the automatic backup when one is due."""
    global _started
    if _started:
        return
    _started = True

    def loop():
        time.sleep(delay)
        while True:
            try:
                if due():
                    create("auto")
            except Exception as exc:
                log.warning("automatic backup failed: %s", exc)
                storage.log_error("backup.auto", exc)
            time.sleep(interval)

    threading.Thread(target=loop, name="db-backup", daemon=True).start()
