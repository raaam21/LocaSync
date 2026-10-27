from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    source_locale: Mapped[str] = mapped_column(String(16), default="en")
    target_locales: Mapped[list[str]] = mapped_column(ARRAY(String(16)))
    app_context: Mapped[str] = mapped_column(Text, default="")
    glossary: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)  # do-not-translate
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Key(Base):
    __tablename__ = "keys"
    __table_args__ = (UniqueConstraint("project_id", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(Text)
    source_text: Mapped[str] = mapped_column(Text)
    context: Mapped[str] = mapped_column(Text, default="")
    source_hash: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(default=True)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    translations: Mapped[list["Translation"]] = relationship(lazy="selectin")


class Translation(Base):
    """status is ok|failed. 'stale' is derived: source_hash != key.source_hash."""

    __tablename__ = "translations"
    __table_args__ = (UniqueConstraint("key_id", "locale"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    key_id: Mapped[int] = mapped_column(ForeignKey("keys.id", ondelete="CASCADE"))
    locale: Mapped[str] = mapped_column(String(16))
    text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    source_hash: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64), default="")
    error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


ACTIVE_JOB = ("queued", "running")


class Job(Base):
    __tablename__ = "jobs"
    # At most one queued/running job per project: dedupe enforced by the DB, not app code.
    __table_args__ = (
        Index(
            "one_active_job_per_project",
            "project_id",
            unique=True,
            postgresql_where="status IN ('queued', 'running')",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))  # sync | retry
    status: Mapped[str] = mapped_column(String(16), default="queued")
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


def status_for(key: Key, locale: str) -> str:
    """missing | ok | stale | failed for one key in one locale."""
    t = next((t for t in key.translations if t.locale == locale), None)
    if t is None:
        return "missing"
    if t.source_hash != key.source_hash:
        return "stale"
    return t.status
