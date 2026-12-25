"""Guards for hostile or broken uploads: zip bombs inside Excel files, decompression-bomb images and
sheets that claim millions of cells. Imported once at start-up so the image limits apply everywhere."""
import io
import warnings
import zipfile

from PIL import Image

MAX_IMAGE_PIXELS = 40_000_000        # ~ 6300 x 6300; far above any logo, photo or scanned page we accept
MAX_XLSX_ENTRIES = 3000
MAX_XLSX_UNCOMPRESSED = 120 * 1024 * 1024
MAX_XLSX_PART = 80 * 1024 * 1024
MAX_XLSX_RATIO = 120                 # real sheet XML compresses ~5-20x; bombs reach 1000x
MAX_SHEET_ROWS = 20_000
MAX_SHEET_COLS = 300

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
# between the limit and twice the limit Pillow only warns; make that an error as well
warnings.simplefilter("error", Image.DecompressionBombWarning)
IMAGE_ERRORS = (Image.DecompressionBombError, Image.DecompressionBombWarning)


class UnsafeFile(ValueError):
    pass


# ---------- file structure (magic bytes) and stored paths ----------

_KINDS = {"pdf": "PDF", "xlsx": "Excel", "xls": "Excel", "csv": "CSV", "png": "PNG", "jpg": "JPG", "jpeg": "JPG", "webp": "WEBP",
          "docx": "Word", "doc": "Word", "pptx": "PowerPoint", "ppt": "PowerPoint", "odp": "عرض تقديمي",
          "ods": "جدول بيانات"}


def signature_ok(name: str, data: bytes) -> bool:
    """Does the content match its extension? A renamed executable, an HTML page saved as .xls or a text file
    called .pdf is refused before any parser sees it."""
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    head = data[:1024]
    checks = {
        "pdf": lambda: b"%PDF-" in head,
        "xlsx": lambda: head.startswith(b"PK\x03\x04"),
        "xls": lambda: head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
        "png": lambda: head.startswith(b"\x89PNG\r\n\x1a\n"),
        "jpg": lambda: head.startswith(b"\xff\xd8\xff"),
        "jpeg": lambda: head.startswith(b"\xff\xd8\xff"),
        "webp": lambda: head[:4] == b"RIFF" and head[8:12] == b"WEBP",
        "csv": lambda: _text_like(data[:65536]),
        "docx": lambda: head.startswith(b"PK\x03\x04"),
        "doc": lambda: head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
        "pptx": lambda: head.startswith(b"PK\x03\x04"),
        "potx": lambda: head.startswith(b"PK\x03\x04"),
        "ppsx": lambda: head.startswith(b"PK\x03\x04"),
        "ppt": lambda: head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
        "odp": lambda: head.startswith(b"PK\x03\x04"),
        "ods": lambda: head.startswith(b"PK\x03\x04"),
    }
    check = checks.get(ext)
    return bool(check and check())


def _text_like(sample: bytes) -> bool:
    """CSV is text: UTF-8/Windows-1256 have no NUL bytes; UTF-16 (with or without a BOM) has them in every
    other byte. Anything else with NULs is a binary file renamed .csv."""
    if b"\x00" not in sample or sample[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return True
    even, odd = sample[0::2], sample[1::2]
    return max(even.count(0) / max(len(even), 1), odd.count(0) / max(len(odd), 1)) > 0.3 and \
        min(even.count(0), odd.count(0)) <= len(sample) // 50


def signature_message(name: str) -> str:
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    return f"الملف «{name}» ليس ملف {_KINDS.get(ext, ext.upper())} صالحًا؛ قد يكون تالفًا أو امتداده لا يطابق محتواه."


def contained(base, path):
    """`path` resolved (symlinks followed) if it stays inside `base`, else None: the last check before any
    read, delete, merge or ZIP of a stored file."""
    from pathlib import Path
    try:
        root = Path(base).resolve()
        full = Path(path).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return full if full != root and full.is_relative_to(root) else None


def check_xlsx(data: bytes) -> None:
    """Reject an .xlsx whose zip would inflate to an unreasonable size before any parser touches it.
    Corrupt archives are left to the parser, which reports them as unreadable."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError):
        return
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_XLSX_ENTRIES:
            raise UnsafeFile("ملف Excel يحتوي على عدد غير معقول من الأجزاء الداخلية.")
        total = 0
        for info in infos:
            size = max(info.file_size, 0)
            total += size
            if size > MAX_XLSX_PART or total > MAX_XLSX_UNCOMPRESSED:
                raise UnsafeFile("ملف Excel كبير جدًا بعد فك ضغطه؛ قسّمه إلى ملفات أصغر.")
            if size > 2 * 1024 * 1024 and size > MAX_XLSX_RATIO * max(info.compress_size, 1):
                raise UnsafeFile("ملف Excel غير سليم (نسبة ضغط غير طبيعية).")


def sheet_bounds(ws) -> tuple[int, int]:
    """Rows/columns worth reading from an openpyxl sheet: a stray cell far away must not make us build
    a grid of billions of empty cells."""
    cells = getattr(ws, "_cells", None)
    if isinstance(cells, dict):  # normal (not read-only) sheet: use the cells that really hold something
        rows = cols = 0
        for (r, c), cell in cells.items():
            if cell.value is not None and r <= MAX_SHEET_ROWS and c <= MAX_SHEET_COLS:
                rows, cols = max(rows, r), max(cols, c)
        for rng in getattr(ws, "merged_cells", None) and ws.merged_cells.ranges or []:
            if rng.min_row <= rows and rng.min_col <= cols:
                rows, cols = min(max(rows, rng.max_row), MAX_SHEET_ROWS), min(max(cols, rng.max_col), MAX_SHEET_COLS)
        return rows, cols
    return min(ws.max_row or 0, MAX_SHEET_ROWS), min(ws.max_column or 0, MAX_SHEET_COLS)
