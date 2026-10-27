import re

PLACEHOLDER_RE = re.compile(
    r"\{\{\s*[\w.]+\s*\}\}"  # {{ name }}  (i18next / jinja)
    r"|\{\w+\}"  # {name}
    r"|%(?:\d+\$)?[sd]"  # %s %d %1$s
    r"|</?\d+>|<\d+\s*/>"  # <0>…</0>, <1/>  (react-i18next Trans)
)


def extract(text: str) -> set[str]:
    # Whitespace-insensitive so "{{name}}" == "{{ name }}".
    return {re.sub(r"\s+", "", m) for m in PLACEHOLDER_RE.findall(text)}


def check(source: str, translation: str) -> list[str]:
    """Placeholders must survive translation unchanged. Sets, not counts: plural
    branches may legitimately repeat a placeholder more or fewer times."""
    src, dst = extract(source), extract(translation)
    return [f"missing `{p}`" for p in sorted(src - dst)] + [
        f"unexpected `{p}`" for p in sorted(dst - src)
    ]
