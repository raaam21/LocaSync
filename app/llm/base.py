from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Item:
    text: str
    context: str = ""
    previous: str | None = None  # last attempt, when repairing
    errors: list[str] = field(default_factory=list)  # why the last attempt was rejected


@dataclass
class Brief:
    """Project-level prompt context."""

    source_locale: str
    app_context: str = ""
    glossary: list[str] = field(default_factory=list)


class Translator(Protocol):
    model: str

    def translate(
        self, items: dict[str, Item], locale: str, brief: Brief
    ) -> tuple[dict[str, str], int]:
        """Return ({path: translation}, tokens_used). Paths may be missing on failure."""
        ...


def get_translator() -> Translator:
    from app.config import settings

    if settings.llm_provider == "openai":
        from app.llm.openai import OpenAITranslator

        return OpenAITranslator()
    from app.llm.fake import FakeTranslator

    return FakeTranslator()
