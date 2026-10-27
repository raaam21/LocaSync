from collections import Counter

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, ProjectDep
from app.core.diff import source_hash
from app.models import Key, Project, status_for
from app.schemas import Coverage, KeyOut, KeyPatch, ProjectCreate, ProjectOut

router = APIRouter()


def active_keys(db: DB, project: Project) -> list[Key]:
    return list(
        db.scalars(
            select(Key).where(Key.project_id == project.id, Key.is_active).order_by(Key.path)
        )
    )


def project_out(db: DB, project: Project) -> ProjectOut:
    keys = active_keys(db, project)
    coverage = {}
    for loc in project.target_locales:
        c = Counter(status_for(k, loc) for k in keys)
        coverage[loc] = Coverage(**{s: c[s] for s in Coverage.model_fields})
    out = ProjectOut.model_validate(project)
    out.total_keys, out.coverage = len(keys), coverage
    return out


def key_out(key: Key, locales: list[str]) -> KeyOut:
    by_loc = {t.locale: t for t in key.translations}
    return KeyOut(
        id=key.id,
        path=key.path,
        source_text=key.source_text,
        context=key.context,
        status={loc: status_for(key, loc) for loc in locales},
        translations={loc: t.text for loc, t in by_loc.items()},
        errors={loc: t.error for loc, t in by_loc.items() if t.error},
    )


@router.post("/projects", status_code=201)
def create_project(body: ProjectCreate, db: DB) -> ProjectOut:
    project = Project(**body.model_dump())
    db.add(project)
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, f"project '{body.slug}' already exists") from None
    return project_out(db, project)


@router.get("/projects")
def list_projects(db: DB) -> list[ProjectOut]:
    return [project_out(db, p) for p in db.scalars(select(Project).order_by(Project.slug))]


@router.get("/projects/{slug}")
def get_project(project: ProjectDep, db: DB) -> ProjectOut:
    return project_out(db, project)


@router.get("/projects/{slug}/keys")
def list_keys(
    project: ProjectDep, db: DB, status: str | None = None, locale: str | None = None
) -> list[KeyOut]:
    # ponytail: no pagination; loads all active keys. Add limit/offset past ~10k keys.
    if locale and locale not in project.target_locales:
        raise HTTPException(404, f"'{locale}' is not a target locale of this project")
    locales = [locale] if locale else project.target_locales
    out = [key_out(k, project.target_locales) for k in active_keys(db, project)]
    if status:
        out = [k for k in out if any(k.status[loc] == status for loc in locales)]
    return out


@router.patch("/keys/{key_id}")
def patch_key(key_id: int, body: KeyPatch, db: DB) -> KeyOut:
    key = db.get(Key, key_id)
    if key is None:
        raise HTTPException(404, "key not found")
    key.context = body.context
    key.source_hash = source_hash(key.source_text, key.context)  # existing translations go stale
    db.commit()
    project = db.get(Project, key.project_id)
    return key_out(key, project.target_locales)
