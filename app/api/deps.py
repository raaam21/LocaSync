import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_session
from app.models import Project

DB = Annotated[Session, Depends(get_session)]


def require_api_key(x_api_key: Annotated[str, Header()] = "") -> None:
    if not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(401, "invalid API key")


def get_project(slug: str, db: DB) -> Project:
    project = db.scalar(select(Project).where(Project.slug == slug))
    if project is None:
        raise HTTPException(404, f"project '{slug}' not found")
    return project


ProjectDep = Annotated[Project, Depends(get_project)]
