from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ToolResult:
    content: bytes
    filename: str
    media_type: str
    parts: list | None = None  # (filename, bytes) pairs a ZIP holds: signed-in users get each saved on its own
    summary: dict | None = None  # {"facts": [(label, value)], "warnings": [text]} shown after the download
    path: Path | None = None  # a large file already on disk: sent and saved from there, `content` stays empty

    def data(self) -> bytes:
        """The file's bytes (read from `path` when it is on disk)."""
        return self.path.read_bytes() if self.path is not None else self.content


@dataclass
class Tool:
    id: str
    name: str
    description: str
    icon: str = "🧰"
    accept: list[str] = field(default_factory=list)
    template: str = ""
    max_files: int = 10
    max_mb: int | None = None  # size of one uploaded file; None: the platform's limit (main.MAX_FILE_MB)

    def process(self, files: list[tuple[str, bytes]], options: dict) -> dict:
        raise NotImplementedError

    def export(self, payload: dict, fmt: str, logo: bytes | None) -> ToolResult:
        raise NotImplementedError

    def preview(self, payload: dict) -> ToolResult:
        """A file shown inside the page (never saved to "ملفاتي"); tools without a preview refuse."""
        raise ValueError("المعاينة غير متاحة لهذه الأداة")

    def context(self) -> dict:
        return {}

    def spool_dir(self):
        """A folder to write a large upload into, chunk by chunk, instead of reading it into memory: process()
        then gets (name, Path) and takes the file over. None: uploads arrive as bytes."""
        return None

    def action(self, name: str, payload: dict) -> dict:
        raise ValueError("الإجراء غير مدعوم")

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "description": self.description,
                "icon": self.icon, "accept": self.accept, "max_files": self.max_files,
                "max_mb": self.max_mb}
