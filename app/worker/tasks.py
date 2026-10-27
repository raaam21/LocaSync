"""The sync job: diff source keys, translate what's missing/stale/failed, store results.

Each batch is its own short transaction, so a crash mid-job keeps finished work.
"""

import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.batching import batches
from app.core.diff import diff, source_hash
from app.core.validate import validate
from app.db import SessionLocal
from app.llm.base import Brief, Item, Translator, get_translator
from app.models import Job, Key, Project, Translation, status_for
from app.worker.lock import project_lock

LOCALE_WORKERS = 4


def run_job(job_id: int, source: dict[str, str] | None = None) -> None:
    """source: flattened en.json for a sync, None for retry-failed."""
    with SessionLocal() as db:
        project = db.get(Project, db.get(Job, job_id).project_id)

    with project_lock(project.id) as acquired:
        if not acquired:
            _finish(job_id, "failed", error="another job holds the project lock")
            return
        _update_job(job_id, status="running")
        started = time.monotonic()
        try:
            stats: dict = {}
            if source is not None:
                stats["keys"] = sync_keys(project.id, source)
            stats["locales"] = translate_project(project, get_translator())
            stats["seconds"] = round(time.monotonic() - started, 2)
            failed = any(s["failed"] for s in stats["locales"].values())
            _finish(job_id, "partial" if failed else "succeeded", stats=stats)
        except Exception as e:
            _finish(job_id, "failed", error=f"{type(e).__name__}: {e}")
            raise


def sync_keys(project_id: int, flat: dict[str, str]) -> dict[str, int]:
    with SessionLocal.begin() as db:
        keys = {k.path: k for k in db.scalars(select(Key).where(Key.project_id == project_id))}
        d = diff(flat, {p: k.source_text for p, k in keys.items() if k.is_active})
        for path in d.new + d.changed:
            key = keys.get(path)  # a "new" path may be a previously removed key coming back
            if key is None:
                key = Key(project_id=project_id, path=path, context="")
                db.add(key)
            key.source_text, key.is_active = flat[path], True
            key.source_hash = source_hash(key.source_text, key.context)
        for path in d.removed:
            keys[path].is_active = False
    return {"new": len(d.new), "changed": len(d.changed), "removed": len(d.removed)}


def translate_project(project: Project, translator: Translator) -> dict[str, dict]:
    with SessionLocal() as db:
        keys = list(db.scalars(select(Key).where(Key.project_id == project.id, Key.is_active)))
    brief = Brief(project.source_locale, project.app_context, project.glossary)
    with ThreadPoolExecutor(LOCALE_WORKERS) as pool:
        futures = {
            loc: pool.submit(
                translate_locale,
                {k.path: k for k in keys if status_for(k, loc) != "ok"},
                loc,
                brief,
                translator,
            )
            for loc in project.target_locales
        }
        return {loc: f.result() for loc, f in futures.items()}


def translate_locale(
    keys: dict[str, Key], locale: str, brief: Brief, translator: Translator
) -> dict:
    started, stats = time.monotonic(), Counter()
    for batch in batches({p: k.source_text for p, k in keys.items()}):
        done, errors = _translate_batch(
            {p: Item(keys[p].source_text, keys[p].context) for p in batch},
            locale,
            brief,
            translator,
            stats,
        )
        rows = [_row(keys[p], locale, t, None, translator.model) for p, t in done.items()]
        rows += [_row(keys[p], locale, None, e, translator.model) for p, e in errors.items()]
        stats["translated"] += len(done)
        stats["failed"] += len(errors)
        stats["batches"] += 1
        _upsert(rows)
    stats = {"translated": 0, "failed": 0, "repaired": 0, **stats}
    stats["seconds"] = round(time.monotonic() - started, 2)
    return stats


def _translate_batch(
    items: dict[str, Item], locale: str, brief: Brief, translator: Translator, stats: Counter
) -> tuple[dict[str, str], dict[str, str]]:
    """First attempt + one repair round for translations that fail validation.
    Returns ({path: text}, {path: error})."""
    done: dict[str, str] = {}
    errors: dict[str, str] = {}
    pending = items
    for attempt in range(2):
        try:
            out, tokens = translator.translate(pending, locale, brief)
            missing = "no translation returned"
        except Exception as e:  # one bad batch shouldn't sink the locale
            out, tokens, missing = {}, 0, f"provider error: {type(e).__name__}: {e}"
        stats["tokens"] += tokens
        repair = {}
        for path, item in pending.items():
            text = out.get(path)
            problems = validate(item.text, text) if text is not None else [missing]
            if not problems:
                done[path] = text
                errors.pop(path, None)
                stats["repaired"] += attempt
                continue
            errors[path] = "; ".join(problems)
            if text is not None:  # resend with the specific complaint
                repair[path] = Item(item.text, item.context, previous=text, errors=problems)
        pending = repair
        if not pending:
            break
    return done, errors


def _row(key: Key, locale: str, text: str | None, error: str | None, model: str) -> dict:
    return {
        "key_id": key.id,
        "locale": locale,
        "text": text,
        "status": "failed" if error else "ok",
        "source_hash": key.source_hash,
        "model": model,
        "error": error,
    }


def _upsert(rows: list[dict]) -> None:
    stmt = insert(Translation).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["key_id", "locale"],
        set_={
            # A failed retry keeps the last good text: export the best we have.
            "text": func.coalesce(stmt.excluded.text, Translation.text),
            "status": stmt.excluded.status,
            "source_hash": stmt.excluded.source_hash,
            "model": stmt.excluded.model,
            "error": stmt.excluded.error,
            "updated_at": func.now(),
        },
    )
    with SessionLocal.begin() as db:
        db.execute(stmt)


def _update_job(job_id: int, **values) -> None:
    with SessionLocal.begin() as db:
        db.execute(update(Job).where(Job.id == job_id).values(**values))


def _finish(job_id: int, status: str, stats: dict | None = None, error: str | None = None):
    _update_job(job_id, status=status, stats=stats or {}, error=error, finished_at=func.now())
