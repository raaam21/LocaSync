from collections import Counter

from app.core.placeholders import PLACEHOLDER_RE
from app.llm.base import Brief, Item


class FakeTranslator:
    """Deterministic stand-in: "[fr] " + text.

    `bad_attempts` maps path -> how many attempts (per locale) drop placeholders,
    to exercise the validate/repair path.
    """

    model = "fake"

    def __init__(self, bad_attempts: dict[str, int] | None = None):
        self.bad_attempts = dict(bad_attempts or {})
        self.calls: list[tuple[str, list[str]]] = []
        self._attempts: Counter[tuple[str, str]] = Counter()

    def translate(self, items: dict[str, Item], locale: str, brief: Brief):
        self.calls.append((locale, list(items)))
        out = {}
        for path, item in items.items():
            text = f"[{locale}] {item.text}"
            self._attempts[locale, path] += 1
            if self._attempts[locale, path] <= self.bad_attempts.get(path, 0):
                text = PLACEHOLDER_RE.sub("", text)
            out[path] = text
        return out, sum(len(i.text) for i in items.values()) // 4
