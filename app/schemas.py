from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Locale = Annotated[str, Field(pattern=r"^[a-z]{2,3}([-_][A-Za-z0-9]{2,8})*$")]


class ProjectCreate(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")
    source_locale: Locale = "en"
    target_locales: list[Locale] = Field(min_length=1)
    app_context: str = ""
    glossary: list[str] = []


class Coverage(BaseModel):
    ok: int
    stale: int
    failed: int
    missing: int


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slug: str
    source_locale: str
    target_locales: list[str]
    app_context: str
    glossary: list[str]
    total_keys: int = 0
    coverage: dict[str, Coverage] = {}


class KeyOut(BaseModel):
    id: int
    path: str
    source_text: str
    context: str
    status: dict[str, str]  # locale -> missing|ok|stale|failed
    translations: dict[str, str | None]
    errors: dict[str, str]


class KeyPatch(BaseModel):
    context: str


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    status: str
    stats: dict
    error: str | None
    created_at: datetime
    finished_at: datetime | None
