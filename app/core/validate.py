from app.core import icu, placeholders


def validate(source: str, translation: str) -> list[str]:
    """Reasons a translation must be rejected; empty list means it's fine."""
    if not translation.strip():
        return ["empty translation"]
    return placeholders.check(source, translation) + icu.check(source, translation)
