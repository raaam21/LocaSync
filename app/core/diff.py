import hashlib
from dataclasses import dataclass, field


def source_hash(text: str, context: str = "") -> str:
    """Identity of what a translation was made from. Changing text or context invalidates it."""
    return hashlib.sha256(f"{text}\0{context}".encode()).hexdigest()


@dataclass
class Diff:
    new: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def diff(incoming: dict[str, str], stored: dict[str, str]) -> Diff:
    """Compare an uploaded source file with the stored *active* keys ({path: text})."""
    return Diff(
        new=[p for p in incoming if p not in stored],
        changed=[p for p in incoming if p in stored and stored[p] != incoming[p]],
        removed=[p for p in stored if p not in incoming],
    )
