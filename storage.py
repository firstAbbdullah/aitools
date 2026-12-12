import json
import logging
import os
import secrets
import threading
import traceback
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = DATA_DIR / "settings.json"
STATS_FILE = DATA_DIR / "stats.json"
ERRORS_FILE = DATA_DIR / "errors.jsonl"
MAX_ERRORS = 300

_lock = threading.Lock()

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("platform")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    # created owner-only: settings.json holds the session secret and the saved key
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load_settings() -> dict:
    with _lock:
        s = _read(SETTINGS_FILE, {})
        if "secret_key" not in s:
            s["secret_key"] = secrets.token_urlsafe(48)  # fallback only; SECRET_KEY from the environment wins
            _write(SETTINGS_FILE, s)
        env_key = os.getenv("SECRET_KEY", "").strip()
        if env_key:  # the environment always wins over the generated key stored on disk
            s["secret_key"] = env_key
        s.setdefault("disabled_tools", [])
        s.setdefault("gemini_api_key", "")
        return s


def update_settings(**changes) -> dict:
    load_settings()
    with _lock:
        s = _read(SETTINGS_FILE, {})  # not load_settings(): a SECRET_KEY from the environment is never written to disk
        s.update(changes)
        _write(SETTINGS_FILE, s)
    return load_settings()


def check_secret_key() -> None:
    key = os.getenv("SECRET_KEY", "").strip()
    if key and len(key) < 32:
        logger.warning("SECRET_KEY is shorter than 32 characters; use a long random value (e.g. python -c "
                       "'import secrets; print(secrets.token_urlsafe(48))')")


def gemini_key() -> tuple[str, str]:
    saved = load_settings().get("gemini_api_key", "")
    if saved:
        return saved, "admin"
    env = os.getenv("GEMINI_API_KEY", "")
    return (env, "env") if env else ("", "none")


def track(event: str, tool: str | None = None, n: int = 1) -> None:
    with _lock:
        st = _read(STATS_FILE, {"totals": {}, "tools": {}, "daily": {}})
        st["totals"][event] = st["totals"].get(event, 0) + n
        if tool:
            t = st["tools"].setdefault(tool, {})
            t[event] = t.get(event, 0) + n
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        d = st["daily"].setdefault(day, {})
        d[event] = d.get(event, 0) + n
        st["daily"] = dict(sorted(st["daily"].items())[-30:])
        st["updated"] = _now()
        _write(STATS_FILE, st)


def stats() -> dict:
    with _lock:
        return _read(STATS_FILE, {"totals": {}, "tools": {}, "daily": {}})


def log_error(source: str, exc: BaseException | str, context: dict | None = None) -> None:
    if isinstance(exc, BaseException):
        msg = f"{type(exc).__name__}: {exc}"
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-3000:]
    else:
        msg, tb = str(exc), ""
    rec = {"time": _now(), "source": source, "message": msg[:1000], "trace": tb, "context": context or {}}
    logger.error("%s: %s | context=%s%s", source, msg, json.dumps(context or {}, ensure_ascii=False),
                 ("\n" + tb) if tb else "")
    with _lock:
        with ERRORS_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        lines = ERRORS_FILE.read_text(encoding="utf-8").splitlines()
        if len(lines) > MAX_ERRORS * 2:
            ERRORS_FILE.write_text("\n".join(lines[-MAX_ERRORS:]) + "\n", encoding="utf-8")
    try:
        track("errors")
    except Exception:
        pass


def errors(limit: int = 100) -> list[dict]:
    with _lock:
        if not ERRORS_FILE.exists():
            return []
        out = deque(maxlen=limit)
        for line in ERRORS_FILE.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return list(reversed(out))


def clear_errors() -> None:
    with _lock:
        ERRORS_FILE.unlink(missing_ok=True)
