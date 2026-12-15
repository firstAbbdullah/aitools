"""Quick look at a finished file before it is downloaded or approved: PDF pages as images, Excel and CSV
sheets as plain tables, so texts, numbers, symbols and table layout can be checked on any screen (phones
included, where a PDF inside a page often shows nothing). Nothing is stored and nothing is counted."""
from __future__ import annotations

import base64
import csv
import io

MAX_PAGES = 12          # pages rendered; the rest are counted only
PAGE_WIDTH = 900        # pixels: sharp on phones, small enough to send quickly
MAX_ROWS, MAX_COLS = 200, 30
KIND = {"pdf": "PDF", "xlsx": "Excel", "csv": "CSV", "pptx": "PowerPoint", "zip": "ZIP"}


def _pdf(content: bytes) -> dict:
    import pymupdf
    from PIL import Image
    pages = []
    with pymupdf.open(stream=content, filetype="pdf") as doc:
        total = doc.page_count
        for page in doc.pages(0, min(total, MAX_PAGES)):
            zoom = PAGE_WIDTH / max(page.rect.width, 1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            buf = io.BytesIO()
            try:
                img.save(buf, "JPEG", quality=82, optimize=True)
            finally:
                img.close()
            pages.append({"src": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
                          "width": pix.width, "height": pix.height})
            del pix
    return {"kind": "pages", "pages": pages, "total": total, "truncated": total > len(pages)}


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.10g}"
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d") if not getattr(value, "hour", 0) and not getattr(value, "minute", 0) else value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def _trim(rows: list[list[str]]) -> tuple[list[list[str]], bool, int]:
    rows = [r for r in rows if any(c.strip() for c in r)]
    total = len(rows)
    width = max((max((i + 1 for i, c in enumerate(r) if c.strip()), default=0) for r in rows), default=0)
    cut = total > MAX_ROWS or width > MAX_COLS
    width = min(width, MAX_COLS)
    return [r[:width] + [""] * (width - len(r[:width])) for r in rows[:MAX_ROWS]], cut, total


def _xlsx(content: bytes) -> dict:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    sheets = []
    try:
        for ws in wb.worksheets[:8]:
            raw = []
            for row in ws.iter_rows(values_only=True):
                raw.append([_cell(v) for v in row[:MAX_COLS + 5]])
                if len(raw) > MAX_ROWS + 50:
                    break
            rows, cut, total = _trim(raw)
            sheets.append({"name": ws.title, "rows": rows, "total": total, "truncated": cut})
        more = len(wb.worksheets) > 8
    finally:
        wb.close()
    return {"kind": "tables", "sheets": sheets, "truncated": more}


def _csv(content: bytes) -> dict:
    text = content.decode("utf-8-sig", errors="replace")
    raw = []
    for row in csv.reader(io.StringIO(text, newline="")):
        raw.append(row[:MAX_COLS + 5])
        if len(raw) > MAX_ROWS + 50:
            break
    rows, cut, total = _trim(raw)
    return {"kind": "tables", "sheets": [{"name": "CSV", "rows": rows, "total": total, "truncated": cut}], "truncated": False}


def render(content: bytes, ext: str) -> dict:
    """A JSON-ready preview of `content`; formats without a quick view say so instead of failing."""
    ext = (ext or "").lower()
    out = {"format": KIND.get(ext, ext.upper()), "ext": ext, "size": len(content)}
    try:
        if ext == "pdf":
            out.update(_pdf(content))
        elif ext == "xlsx":
            out.update(_xlsx(content))
        elif ext == "csv":
            out.update(_csv(content))
        else:
            out.update(kind="none", message=f"لا تتوفر معاينة سريعة لملفات {out['format']}؛ نزّل الملف لفتحه في برنامجه.")
    except Exception:  # a preview must never block the work: the download still works
        out = {**out, "kind": "none", "message": "تعذّرت معاينة هذا الملف، ويمكنك تنزيله وفتحه مباشرة."}
    return out
