# LocaSync: implementation plan

Personal, interview-showcase rebuild of an internal work tool (`internal-ai/django-translation-system`, a Localazy replacement).
Core idea: en.json in → changed keys translated by an LLM → `<locale>.json` out.
Target: ~1.5–2k lines of Python, clean and tested, with design decisions you can defend. Present it as a personal rebuild inspired by the work tool.

**Status:** M0–M7 implemented (GCS upload and demo GIF skipped).

## Lessons from v1 (the original's flaws, each fixed below)
- Whole LLM job ran synchronously inside one HTTP request (gunicorn timeout 1200 s), wrapped in one DB transaction → a failure rolled back everything.
- Project lock + rate limits lived in LocMemCache → per-process, so they didn't work across workers or instances.
- Staleness was detected by comparing timestamps → fragile.
- Batch prompts dropped parent contexts; the reply was parsed from `KEY_<id>:` text lines.
- Keys removed from en.json were never cleaned up.
- Export made one DB query per key per locale.
- No tests.

## 1. Stack
| Concern | Choice | Why |
|---|---|---|
| API | FastAPI + Pydantic v2 | Typed request/response models, automatic OpenAPI docs |
| DB | Postgres + SQLAlchemy 2.0 + Alembic | Proper schema migrations |
| Background jobs | RQ + Redis | Simpler than Celery; Redis also provides the lock |
| LLM | OpenAI SDK behind a small provider interface | Fake provider for tests, other LLMs later |
| Config | pydantic-settings | Reads `.env` into typed settings |
| UI | Jinja + htmx (2–3 pages) | No JS build step |
| Dev/CI | Docker Compose, pytest, ruff, GitHub Actions | |

## 2. Repo layout
```
locasync/
├── app/
│   ├── main.py            # FastAPI app + routers
│   ├── config.py
│   ├── db.py              # engine/session
│   ├── models.py          # SQLAlchemy models
│   ├── schemas.py         # Pydantic I/O
│   ├── api/               # projects.py, jobs.py, export.py
│   ├── core/              # PURE logic, no I/O → most tests live here
│   │   ├── flatten.py     # flatten/unflatten
│   │   ├── diff.py        # hash-based change detection
│   │   ├── placeholders.py
│   │   ├── icu.py         # ICU plural validation
│   │   └── batching.py    # token-budget batching
│   ├── llm/               # base.py (Protocol), openai.py, fake.py, prompts.py
│   ├── worker/            # tasks.py (sync job), lock.py
│   ├── storage/           # export.py, gcs.py (optional)
│   └── web/               # templates + htmx views
├── migrations/
├── tests/
├── examples/              # sample en.json + GitHub Action workflow
├── docker-compose.yml
└── README.md
```
Keeping pure logic in `core/`, away from DB and network code, is an interview talking point.

## 3. Data model
- **projects**: `id, slug, source_locale, target_locales[], app_context, created_at`
- **keys**: `id, project_id, path, source_text, context, source_hash, is_active, updated_at`. Unique `(project_id, path)`.
- **translations**: `id, key_id, locale, text, status (ok|failed|stale), source_hash, model, error, updated_at`. Unique `(key_id, locale)`.
- **jobs**: `id, project_id, status (queued|running|succeeded|partial|failed), stats JSON, error, created_at, finished_at`

Staleness: a translation is out of date when its `source_hash` ≠ its key's `source_hash` (`sha256(source + context)`).
Removed keys: `is_active=false`, excluded from export.

## 4. API
```
POST   /projects                         create
GET    /projects/{slug}                  detail + coverage per locale
POST   /projects/{slug}/sync             body: en.json (or URL) → 202 {job_id}
POST   /projects/{slug}/retry-failed     → 202 {job_id}
GET    /jobs/{id}                        status + stats
GET    /projects/{slug}/locales/{loc}.json   export (ETag from content hash)
GET    /projects/{slug}/keys?status=failed&locale=fr
PATCH  /keys/{id}                        edit key context → marks translations stale
GET    /healthz
```
Auth: single `X-API-Key` header. No user system.

## 5. Sync pipeline (worker task)
1. Flatten en.json → `{path: text}`.
2. Diff against stored keys: new → create; hash changed → update + mark translations stale; missing → `is_active=false`.
3. Work = every active key × target locale with no translation, or a stale/failed one.
4. Batch per locale by token budget (chars ÷ 4), not a fixed count.
5. Translate via provider with structured JSON in/out (`{path: text}`).
6. Validate (section 6). Invalid → one repair attempt → else `failed` with reason.
7. Upsert (`INSERT … ON CONFLICT`), one short transaction per batch.
8. Finish job as `succeeded`/`partial` with stats (counts, tokens, duration).

Running the same input twice translates nothing.

## 6. Placeholders + ICU
- Regex-extract `{name}`, `{{ x }}`, `%s`/`%d`, `<0>…</0>` tags.
- Keep placeholders inline (no token swap); validate the translation has the same placeholder set as the source.
- ICU check (~80-line hand parser): balanced braces, same argument names, every `plural`/`select` has `other`; translate branch text only, keep keywords.
- Repair prompt: resend failed item with the specific error ("missing `{count}`").

## 7. LLM layer
- `class Translator(Protocol): def translate(batch, locale, context) -> dict[str, str]`
- OpenAI impl: JSON-schema output, tenacity retries on 429/5xx with backoff, timeout.
- Fake impl: deterministic (`"[fr] " + text`), option to drop a placeholder on purpose to test repair.
- Prompt: app → parent → key context, plus a do-not-translate glossary.

## 8. Concurrency
- Project lock: Redis `SET lock:{project} <token> NX EX 900`, released by compare-and-delete Lua script.
- Dedupe: if a sync is queued/running, return the existing job id.
- Locales run in parallel within a job (small thread pool); show timings in the demo.

## 9. Export + delivery
- `GET …/{locale}.json` rebuilds nested JSON with ETag + Cache-Control, single query.
- Optional `--upload` to GCS/S3 behind an interface (build last).
- `examples/github-action.yml` calls `/sync` when en.json changes on main.

## 10. UI (htmx)
1. Projects list with per-locale coverage bars.
2. Project page: key table, status chip per locale, failed/stale filters, retry button.
3. Job page: live status via htmx polling every 2 s.

## 11. Testing
- Unit (`core/`): flatten/unflatten round-trips (arrays, dotted keys), diff cases, placeholders, ICU edge cases, batching.
- Integration: sync job on Dockerised Postgres + fake provider (re-runs do nothing, repair path, inactive keys).
- API: `httpx.AsyncClient`.
- CI: GitHub Actions with ruff + pytest, Postgres and Redis service containers.
- ~30 meaningful tests; don't chase coverage.

## 12. Milestones
| # | Deliverable | Size |
|---|---|---|
| M0 | Skeleton: Compose (api, worker, db, redis), config, healthz, CI | ~0.5 day |
| M1 | `core/` pure logic + unit tests | ~1 day |
| M2 | Models, migrations, project/key API | ~1 day |
| M3 | Worker, lock, sync job, OpenAI + fake providers | ~1–1.5 days |
| M4 | Validation + repair, retry-failed, job stats | ~1 day |
| M5 | Export endpoint, GitHub Action example, optional GCS | ~0.5 day |
| M6 | htmx UI | ~1 day |
| M7 | README (diagram, trade-offs, "at scale"), demo GIF, seed script | ~0.5 day |

## 13. README content for interviewers
- Trade-offs: RQ vs Celery, content hash vs timestamps, inline placeholders vs token swap, per-batch transactions.
- At scale: translation memory across projects, embedding-based glossary lookup, per-tenant quotas, human review for flagged strings, Batch API for cost.
- Lessons from v1 (list above).

## Defaults chosen (changeable)
RQ (Celery only to show familiarity) · htmx (React only for frontend-heavy roles) · CDN optional, built last.
