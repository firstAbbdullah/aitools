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
