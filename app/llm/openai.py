import json

from openai import OpenAI

from app.config import settings
from app.llm.base import Brief, Item
from app.llm.prompts import build_messages

# An array instead of {path: text}: strict JSON schema needs fixed property names.
SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"key": {"type": "string"}, "text": {"type": "string"}},
                "required": ["key", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["translations"],
    "additionalProperties": False,
}


class OpenAITranslator:
    def __init__(self):
        # The SDK retries 429/5xx/timeouts with exponential backoff.
        self.client = OpenAI(api_key=settings.openai_api_key, timeout=120, max_retries=5)
        self.model = settings.openai_model

    def translate(self, items: dict[str, Item], locale: str, brief: Brief):
        r = self.client.chat.completions.create(
            model=self.model,
            messages=build_messages(items, locale, brief),
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "translations", "strict": True, "schema": SCHEMA},
            },
        )
        data = json.loads(r.choices[0].message.content or "{}")
        out = {t["key"]: t["text"] for t in data.get("translations", []) if t["key"] in items}
        return out, r.usage.total_tokens if r.usage else 0
