import json

from app.llm.base import Brief, Item

SYSTEM = """You translate UI strings for a software product from {source} to {locale}.
{app_context}
Rules:
- Keep every placeholder exactly as written: {{name}}, {{{{ name }}}}, %s, %1$d, <0>…</0>, <1/>.
- ICU messages ({{count, plural, …}} / {{g, select, …}}): keep argument names and keywords;
  translate only the text inside branches. Use the plural categories correct for {locale}.
- Never translate these terms: {glossary}
- Match the tone and length of a UI label; don't add explanations.
Return one translation per input key."""


def build_messages(items: dict[str, Item], locale: str, brief: Brief) -> list[dict]:
    system = SYSTEM.format(
        source=brief.source_locale,
        locale=locale,
        app_context=f"About the app: {brief.app_context}" if brief.app_context else "",
        glossary=", ".join(brief.glossary) or "(none)",
    )
    payload = []
    for key, item in items.items():
        entry = {"key": key, "text": item.text}
        if item.context:
            entry["context"] = item.context
        if item.errors:
            entry["rejected_translation"] = item.previous
            entry["fix"] = item.errors
        payload.append(entry)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
