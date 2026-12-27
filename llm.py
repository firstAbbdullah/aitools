import json
import os
import threading

from pydantic import BaseModel

import storage

MODEL = "gemini-3.5-flash-lite"  # the default; Google retires models, so the admin page can name another


def model() -> str:
    return (storage.load_settings().get("gemini_model") or os.getenv("GEMINI_MODEL", "") or MODEL).strip()
FIELDS = ["specialty", "day", "time_slot", "level", "trainer", "subject", "room"]

PROMPT = """You extract Arabic training timetables into structured rows.
Return a JSON array; each item is one class session with keys:
specialty, day, time_slot, level, trainer, subject, room (all strings, "" if unknown).
Rules:
- Tables are Arabic right-to-left; merged cells apply to every row/column they span.
- day: one of الأحد، الاثنين، الثلاثاء، الأربعاء، الخميس، الجمعة، السبت.
- time_slot: "HH:MM-HH:MM" in 24h when times are present, else the period label as written.
- level is the section/level/group code; trainer is the person teaching; room is the hall/lab.
- One item per (day, time slot, section). Do not invent data. Output JSON only."""


class Session(BaseModel):
    specialty: str = ""
    day: str = ""
    time_slot: str = ""
    level: str = ""
    trainer: str = ""
    subject: str = ""
    room: str = ""


def available() -> bool:
    return bool(storage.gemini_key()[0])


_clients: dict = {}
_clients_lock = threading.Lock()


def _client():
    """One client per key, kept for the process: a client made and dropped in one expression is garbage
    collected mid-request, which closes its connection ("the client has been closed")."""
    from google import genai
    key, _ = storage.gemini_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY not configured")
    with _clients_lock:
        client = _clients.get(key)
        if client is None:
            _clients.clear()  # a new key replaces the old one
            client = _clients[key] = genai.Client(api_key=key)
        return client


def generate_json(contents, schema, temperature: float = 0):
    from google.genai import types
    resp = _client().models.generate_content(
        model=model(),
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema,
            temperature=temperature,
        ),
    )
    storage.track("ai_calls")
    return json.loads(resp.text or "null")


def _call(contents) -> list[dict]:
    data = generate_json(contents, list[Session]) or []
    if isinstance(data, dict):
        data = data.get("items") or data.get("sessions") or []
    return [{k: str(d.get(k, "") or "").strip() for k in FIELDS} for d in data if isinstance(d, dict)]


def structure_table(table_text: str, hint: str = "") -> list[dict]:
    head = f"{PROMPT}\nContext: {hint}\nTable (tab separated, rows top to bottom):\n"
    return _call([head + table_text])


def extract_pdf(data: bytes) -> list[dict]:
    from google.genai import types
    return _call([types.Part.from_bytes(data=data, mime_type="application/pdf"), PROMPT])


IMAGE_HINT = """The image is a photo or scan of an Arabic timetable. Read it right-to-left:
the first column on the RIGHT is usually days or row labels, and time periods run from right to left.
Merged cells span several periods or rows; repeat their content for each covered slot."""


def extract_image(data: bytes, mime_type: str) -> list[dict]:
    from google.genai import types
    return _call([types.Part.from_bytes(data=data, mime_type=mime_type), PROMPT + "\n" + IMAGE_HINT])


def test_key() -> str:
    resp = _client().models.generate_content(model=model(), contents=["Reply with: OK"])
    return (resp.text or "").strip()
