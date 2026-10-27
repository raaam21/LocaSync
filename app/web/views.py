"""Server-rendered UI. htmx handles the retry button and live job polling."""

import secrets
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.api.deps import DB, ProjectDep
from app.api.jobs import enqueue
from app.api.projects import list_keys, project_out
from app.config import settings
from app.models import Job, Project

basic = HTTPBasic(realm="LocaSync")


def require_basic(creds: Annotated[HTTPBasicCredentials, Depends(basic)]) -> None:
    # Browsers can't send X-API-Key, so the UI takes the API key as the Basic-auth password.
    if not secrets.compare_digest(creds.password, settings.api_key):
        raise HTTPException(401, "invalid API key", headers={"WWW-Authenticate": "Basic"})


router = APIRouter(prefix="/ui", dependencies=[Depends(require_basic)])
templates = Jinja2Templates(Path(__file__).parent / "templates")
FINISHED = {"succeeded", "partial", "failed"}


@router.get("/", response_class=HTMLResponse)
def projects_page(request: Request, db: DB):
    projects = [project_out(db, p) for p in db.scalars(select(Project).order_by(Project.slug))]
    return templates.TemplateResponse(request, "projects.html", {"projects": projects})


@router.get("/projects/{slug}", response_class=HTMLResponse)
def project_page(request: Request, project: ProjectDep, db: DB, status: str = "", locale: str = ""):
    jobs = db.scalars(
        select(Job).where(Job.project_id == project.id).order_by(Job.id.desc()).limit(5)
    )
    ctx = {
        "project": project_out(db, project),
        "keys": list_keys(project, db, status or None, locale or None),
        "jobs": list(jobs),
        "status": status,
        "locale": locale,
    }
    return templates.TemplateResponse(request, "project.html", ctx)


@router.post("/projects/{slug}/retry")
def retry(project: ProjectDep, db: DB):
    job = enqueue(db, project.id, "retry", None)
    return Response(headers={"HX-Redirect": f"/ui/jobs/{job.id}"})


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_page(request: Request, job_id: int, db: DB, partial: bool = False):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    ctx = {"job": job, "project": db.get(Project, job.project_id), "done": job.status in FINISHED}
    return templates.TemplateResponse(request, "job_status.html" if partial else "job.html", ctx)
