from dataclasses import dataclass, field


@dataclass
class ToolResult:
    content: bytes
    filename: str
    media_type: str


@dataclass
class Tool:
    id: str
    name: str
    description: str
    icon: str = "🧰"
    accept: list[str] = field(default_factory=list)
    template: str = ""

    def process(self, files: list[tuple[str, bytes]], options: dict) -> dict:
        raise NotImplementedError

    def export(self, payload: dict, fmt: str, logo: bytes | None) -> ToolResult:
        raise NotImplementedError

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "description": self.description,
                "icon": self.icon, "accept": self.accept}
