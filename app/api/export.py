import hashlib
import json

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import and_, func, select

from app.api.deps import DB, ProjectDep
from app.core.flatten import unflatten
from app.models import Key, Translation

router = APIRouter()


@router.get("/projects/{slug}/locales/{locale}.json")
def export_locale(locale: str, project: ProjectDep, db: DB, request: Request) -> Response:
    """Same shape as the source file. Untranslated keys fall back to the source text,
    so list indices never shift and the file is always complete."""
    if locale == project.source_locale:
        text = Key.source_text
        query = select(Key.path, text)
    elif locale in project.target_locales:
        text = func.coalesce(Translation.text, Key.source_text)
        query = select(Key.path, text).outerjoin(
            Translation, and_(Translation.key_id == Key.id, Translation.locale == locale)
        )
    else:
        raise HTTPException(404, f"'{locale}' is not a locale of this project")

    rows = db.execute(query.where(Key.project_id == project.id, Key.is_active).order_by(Key.id))
    body = json.dumps(unflatten(dict(rows.all())), ensure_ascii=False, indent=2).encode()
    etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}  # always revalidate; 304s are cheap
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)
