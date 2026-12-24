"""How full the server's disk is, for the admin dashboard: free space, what the data folder holds, and how many
accounts are close to their quota. The folder walk is cached for a few minutes so opening the dashboard stays quick."""
import os
import shutil
import time

import db
import portfolio_evidence
import storage
import uploads
import user_files

WARN_AT = 85      # percent of the disk used: a warning on the dashboard
CRITICAL_AT = 93  # percent: an urgent warning (uploads may soon fail)
CACHE_SECONDS = 300
GROUPS = {"files": "ملفاتي (ملفات الحسابات)", "portfolio": "ملفات الإنجاز", "logos": "الشعارات",
          "cache": "ملفات مؤقتة", "backups": "نسخ احتياطية", "lo-profile": "ملفات النظام"}
_cache: dict = {}


def _size(path) -> int:
    total = 0
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        total += _size(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total


def _folders() -> list[dict]:
    now = time.monotonic()
    if _cache.get("at") and now - _cache["at"] < CACHE_SECONDS:
        return _cache["parts"]
    sizes: dict[str, int] = {}
    entries = []
    for folder in (storage.DATA_DIR, uploads.STORAGE_DIR):  # the uploads folder is shown by what it holds
        try:
            entries += [e for e in os.scandir(folder) if not (folder == storage.DATA_DIR and e.path == str(uploads.STORAGE_DIR))]
        except OSError:
            pass
    for e in entries:
        try:
            size = _size(e.path) if e.is_dir(follow_symlinks=False) else e.stat(follow_symlinks=False).st_size
        except OSError:
            continue
        label = GROUPS.get(e.name, "قاعدة البيانات" if e.name.startswith("platform.db") else "أخرى")
        sizes[label] = sizes.get(label, 0) + size
    parts = sorted(({"label": k, "bytes": v} for k, v in sizes.items()), key=lambda p: -p["bytes"])
    _cache.update(at=now, parts=parts)
    return parts


def report() -> dict:
    disk = shutil.disk_usage(storage.DATA_DIR)
    usable = disk.used + disk.free  # as df counts it: the blocks the system keeps for itself are left out
    percent = round(100 * disk.used / usable, 1) if usable else 0.0
    level = "critical" if percent >= CRITICAL_AT else "warn" if percent >= WARN_AT else "ok"
    return {"total": disk.total, "used": disk.used, "free": disk.free, "percent": percent, "level": level,
            "warn_at": WARN_AT, "critical_at": CRITICAL_AT, "folders": _folders(),
            "near_quota": {"files": db.accounts_near_quota("user_files", user_files.MAX_BYTES_PER_USER),
                           "portfolio": db.accounts_near_quota("portfolio_files", portfolio_evidence.MAX_OWNER_BYTES)}}
