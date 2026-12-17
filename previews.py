"""Quick look at a finished file before it is downloaded or approved: PDF pages as images, Excel and CSV
sheets as plain tables, so texts, numbers, symbols and table layout can be checked on any screen (phones
included, where a PDF inside a page often shows nothing). Nothing is stored and nothing is counted.

Previews come in pieces so they open fast whatever the file's size: the first few pages (or the first rows of
each sheet) at once, the rest when the reader scrolls to them (`start`/`count` for pages, `sheet`/`offset` for
rows). A file is read from its path where possible, so a large file is never held whole in memory, and every
PDF or workbook opened here is closed in `finally`."""
from __future__ import annotations

import base64
import csv
import io
from pathlib import Path

import tempfiles

FIRST_PAGES = 3         # pages in the first answer: the dialog opens after these
MAX_BATCH = 6           # pages in one later request
PAGE_WIDTH = 760        # pixels: sharp enough to read on phones, small enough to arrive quickly
JPEG_QUALITY = 70
FIRST_ROWS = 100        # rows of each sheet in the first answer
MORE_ROWS = 200         # rows in one "more rows" request
MAX_COLS = 30
MAX_SHEETS = 12
KIND = {"pdf": "PDF", "xlsx": "Excel", "csv": "CSV", "pptx": "PowerPoint", "zip": "ZIP", "docx": "Word"}

Source = bytes | Path


def _int(v, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


# ---------- PDF ----------

def _pdf(src: Source, start: int, count: int) -> dict:
    import pymupdf
    doc = pymupdf.open(src) if isinstance(src, Path) else pymupdf.open(stream=src, filetype="pdf")
    try:
        total = doc.page_count
        start = min(start, max(total - 1, 0))
        end = min(total, start + count)
        pages = []
        for n in range(start, end):
            page = doc[n]
            zoom = PAGE_WIDTH / max(page.rect.width, 1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            try:
                data = pix.tobytes("jpg", jpg_quality=JPEG_QUALITY)
                pages.append({"n": n + 1, "src": "data:image/jpeg;base64," + base64.b64encode(data).decode(),
                              "width": pix.width, "height": pix.height})
            finally:
                del pix
        # the shape of the pages not sent yet, so the reader can lay them out (and jump to them) before they arrive
        shape = doc[0].rect if total else None
        ratio = round(shape.height / max(shape.width, 1), 4) if shape else 1.414
    finally:
        doc.close()
        tempfiles.release_mupdf()
    return {"kind": "pages", "pages": pages, "total": total, "start": start + 1, "next": end + 1 if end < total else None,
            "ratio": ratio, "truncated": False}


# ---------- tables ----------

def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.10g}"
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d") if not getattr(value, "hour", 0) and not getattr(value, "minute", 0) else value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def _block(rows_iter, offset: int, limit: int, width: list | None = None) -> tuple[list[list[str]], bool]:
    """`limit` non-empty rows after skipping `offset` non-empty ones; True when more rows follow.
    `width`, when given, gets the widest row seen (columns past MAX_COLS are not shown)."""
    out, seen = [], 0
    for row in rows_iter:
        if width is not None and len(row) > width[0]:
            width[0] = len(row)
        cells = [_cell(v) for v in row[:MAX_COLS]]
        if not any(c.strip() for c in cells):
            continue
        if seen >= offset:
            if len(out) == limit:
                return out, True
            out.append(cells)
        seen += 1
    return out, False


def _square(rows: list[list[str]]) -> list[list[str]]:
    width = max((max((i + 1 for i, c in enumerate(r) if c.strip()), default=0) for r in rows), default=0)
    return [r[:width] + [""] * (width - len(r[:width])) for r in rows]


def _xlsx(src: Source, sheet: int | None, offset: int) -> dict:
    from openpyxl import load_workbook
    wb = load_workbook(src if isinstance(src, Path) else io.BytesIO(src), read_only=True, data_only=True)
    try:
        sheets = []
        targets = list(enumerate(wb.worksheets[:MAX_SHEETS]))
        if sheet is not None:
            targets = [t for t in targets if t[0] == sheet]
        for i, ws in targets:
            limit = FIRST_ROWS if sheet is None else MORE_ROWS
            rows, more = _block(ws.iter_rows(values_only=True), offset if sheet is not None else 0, limit)
            wide = (ws.max_column or 0) > MAX_COLS
            sheets.append({"index": i, "name": ws.title, "rows": _square(rows), "offset": offset if sheet is not None else 0,
                           "more": more, "total": ws.max_row or len(rows), "wide": wide})
        extra = len(wb.worksheets) > MAX_SHEETS
    finally:
        wb.close()
    return {"kind": "tables", "sheets": sheets, "truncated": extra}


def _csv(src: Source, offset: int, more_only: bool) -> dict:
    raw = src.read_bytes() if isinstance(src, Path) else src
    text = raw.decode("utf-8-sig", errors="replace")
    del raw
    reader = csv.reader(io.StringIO(text, newline=""))
    width = [0]
    rows, more = _block(reader, offset, MORE_ROWS if more_only else FIRST_ROWS, width)
    total = sum(1 for line in text.splitlines() if line.strip())
    return {"kind": "tables", "sheets": [{"index": 0, "name": "CSV", "rows": _square(rows), "offset": offset, "more": more,
                                          "total": total, "wide": width[0] > MAX_COLS}], "truncated": False}


def render(src: Source, ext: str, start=1, count=None, sheet=None, offset=0) -> dict:
    """A JSON-ready piece of the preview of `src` (bytes or a file path). PDF: pages from `start` (1-based),
    `count` of them. Tables: the first rows of every sheet, or with `sheet` the rows after `offset`. Formats
    without a quick view say so instead of failing."""
    ext = (ext or "").lower()
    size = src.stat().st_size if isinstance(src, Path) else len(src)
    out = {"format": KIND.get(ext, ext.upper()), "ext": ext, "size": size}
    try:
        if ext == "pdf":
            first = count in (None, "")
            out.update(_pdf(src, _int(start, 1, 1, 100000) - 1, FIRST_PAGES if first else _int(count, MAX_BATCH, 1, MAX_BATCH)))
        elif ext in ("xlsx", "csv"):
            sheet = None if sheet in (None, "") else _int(sheet, 0, 0, MAX_SHEETS)
            off = _int(offset, 0, 0, 10_000_000)
            out.update(_xlsx(src, sheet, off) if ext == "xlsx" else _csv(src, off, sheet is not None))
        else:
            out.update(kind="none", message=f"لا تتوفر معاينة سريعة لملفات {out['format']}؛ نزّل الملف لفتحه في برنامجه.")
    except Exception:  # a preview must never block the work: the download still works
        out = {**out, "kind": "none", "message": "تعذّرت معاينة هذا الملف، ويمكنك تنزيله وفتحه مباشرة."}
    return out
