from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException
from rq import Queue
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import object_session

from app.api.deps import DB, ProjectDep
from app.core.flatten import flatten
from app.models import ACTIVE_JOB, Job
from app.schemas import JobOut
from app.worker.lock import LOCK_TTL, lock_key, redis

router = APIRouter()
queue = Queue(connection=redis)


def enqueue(db: DB, project_id: int, kind: str, source: dict[str, str] | None) -> Job:
    active = db.scalar(select(Job).where(Job.project_id == project_id, Job.status.in_(ACTIVE_JOB)))
    if active and _abandoned(active):
        active.status, active.error = "failed", "abandoned (worker died?)"
        db.commit()
        active = None
    if active:
        return active  # dedupe: a sync is already queued/running

    job = Job(project_id=project_id, kind=kind)
    db.add(job)
    try:
        db.commit()
    except IntegrityError:  # lost a race with a concurrent request; return the winner's job
        db.rollback()
        return db.scalar(
            select(Job).where(Job.project_id == project_id, Job.status.in_(ACTIVE_JOB))
        )
    queue.enqueue("app.worker.tasks.run_job", job.id, source, job_timeout=LOCK_TTL)
    return job


def _abandoned(job: Job) -> bool:
    db_now = object_session(job).scalar(select(func.now()))
    too_old = job.created_at < db_now.replace(tzinfo=None) - timedelta(seconds=LOCK_TTL * 2)
    return too_old and not redis.exists(lock_key(job.project_id))


@router.post("/projects/{slug}/sync", status_code=202)
def sync(project: ProjectDep, db: DB, source: Annotated[dict[str, Any], Body()]) -> JobOut:
    """Body: the source-locale JSON file (e.g. en.json) as-is."""
    try:
        flat = flatten(source)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return JobOut.model_validate(enqueue(db, project.id, "sync", flat))


@router.post("/projects/{slug}/retry-failed", status_code=202)
def retry_failed(project: ProjectDep, db: DB) -> JobOut:
    return JobOut.model_validate(enqueue(db, project.id, "retry", None))


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: DB) -> JobOut:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return JobOut.model_validate(job)
