# LocaSync

Upload `en.json`, get `<locale>.json` back. Only keys that changed are sent to the LLM.

A personal rebuild of an internal translation tool I worked on (a Localazy replacement).
The original worked, but had structural problems (see [Lessons from v1](#lessons-from-v1)).
This version fixes them.

```mermaid
flowchart LR
    CI[GitHub Action / curl] -- POST /sync en.json --> API[FastAPI]
    API -- flatten + validate --> API
    API -- job row + enqueue --> R[(Redis)]
    R --> W[RQ worker]
    W -- lock:project --> R
    W -- diff keys, upsert per batch --> PG[(Postgres)]
    W -- batch per locale --> LLM[OpenAI / fake]
    API -- GET /locales/fr.json + ETag --> PG
    UI[htmx UI] --> API
```

## Quick start

```bash
cp .env.example .env            # LLM_PROVIDER=fake works without an API key
docker compose up -d --build
python scripts/seed.py          # creates "demo", syncs examples/en.json
open http://localhost:8000/ui/  # Basic auth: any user, password = API_KEY
```

Tests (needs the compose Postgres on :5432 and a Redis on :6379):

```bash
uv sync && uv run pytest
```

## API

All routes need the `X-API-Key` header.

| | |
|---|---|
| `POST /projects` | `{slug, target_locales, app_context?, glossary?}` |
| `GET /projects/{slug}` | Coverage per locale (`ok / stale / failed / missing`) |
| `POST /projects/{slug}/sync` | Body is the `en.json` file as-is → `202 {id}` |
| `POST /projects/{slug}/retry-failed` | Re-runs failed, stale and missing keys → `202 {id}` |
| `GET /jobs/{id}` | Status and stats (keys diffed; per locale: translated, repaired, failed, tokens, seconds) |
| `GET /projects/{slug}/keys?status=failed&locale=fr` | Keys with per-locale status, text and error |
| `PATCH /keys/{id}` | `{context}`. Makes the key's translations stale |
| `GET /projects/{slug}/locales/{locale}.json` | Export, with `ETag` / `304` |

Interactive docs are at `/docs`. `examples/github-action.yml` triggers a sync when `en.json` changes on `main`.

## How a sync works

1. The API flattens the JSON (`{"a": {"b": "x"}}` → `{"a.b": "x"}`) and rejects non-string values with a 422.
   It then inserts a job and enqueues it. A partial unique index allows only one queued or running job per project,
   so a second sync returns the existing job id.
2. The worker takes `SET lock:project:<id> <token> NX EX 900` and releases it with a compare-and-delete Lua script.
3. It diffs the file against the stored keys: new paths are inserted, changed text is updated, and missing paths are set to `is_active=false`.
4. For each target locale, in parallel threads, it collects every active key whose status isn't `ok`.
   It batches them by a token budget (chars ÷ 4), sends each batch to the LLM with a strict JSON schema,
   and validates every result: placeholders `{x}` `{{ x }}` `%s` `<0></0>`, then the ICU structure.
5. Rejected items get **one** repair call that includes the specific complaint (`missing {name}`); after that they're `failed`.
6. Each batch is upserted (`INSERT … ON CONFLICT`) in its own short transaction.
7. The job ends `succeeded`, `partial` (some keys failed) or `failed`.

Running the same file twice makes zero LLM calls.

## Design decisions and trade-offs

- **Content hash, not timestamps, for staleness.** `key.source_hash = sha256(text + context)`.
  A translation stores the hash it was made from, and it's stale when the two differ. Nothing has to "mark"
  translations stale, so there's nothing to forget: editing a key's context in the UI and changing its text in
  `en.json` invalidate translations through the same path.
- **RQ over Celery.** One queue and one task type don't need Celery's routing, beat or result backends.
  Redis is already needed for the lock.
- **Placeholders stay inline, and are validated instead of swapped for tokens.** Swapping `{name}` → `__PH0__` protects
  placeholders but hides meaning from the model (`{count}` vs `{name}` matters for grammar). Modern models
  keep placeholders reliably, and validation plus one targeted repair catches the rest.
- **Per-batch transactions.** If a job dies at batch 40 of 50, the first 39 batches are kept. The next sync picks up only what's left.
- **Failures keep the last good text.** A failed retranslation doesn't erase what users currently see.
- **Export falls back to source text.** A locale file always has the same shape as `en.json`. This matters for arrays:
  leaving out `[0]` would shift every index after it.
- **Hand-written ICU checker (~100 lines), not a dependency.** It only needs brace balance, argument names and types,
  an `other` branch, and unchanged `select` keys. Plural categories may differ between languages (Polish adds `few`/`many`).
- **The OpenAI SDK's built-in retries** (exponential backoff on 429/5xx) instead of tenacity.
- **Pure logic in `app/core/`.** Flatten, diff, placeholders, ICU, batching and validation do no I/O,
  so they're tested with plain asserts.

## Lessons from v1

| v1 | v2 |
|---|---|
| Whole LLM job ran inside one HTTP request (1200 s gunicorn timeout) | `202` + background worker + job status |
| One DB transaction for everything, so one failure lost everything | One short transaction per batch |
| Project lock and rate limits in `LocMemCache` (per process) | Redis lock with a TTL and token-checked release; dedupe enforced by the DB |
| Staleness compared timestamps | Content hash |
| Replies parsed from `KEY_<id>:` text lines | Strict JSON-schema output |
| Removed keys never cleaned up | `is_active=false`, excluded from export, reactivated if they come back |
| Export made one query per key per locale | One query per export |
| No tests | Unit tests for `core/`, integration tests on Postgres + Redis with a fake LLM, CI |

## At scale

- **Translation memory**: reuse an existing translation of the same `(text, context)` across projects before calling the LLM.
- **Glossary via embeddings**: pick the relevant glossary entries per batch instead of sending them all.
- **OpenAI Batch API** for large initial syncs (about 50% cheaper; latency doesn't matter for a background job).
- **Per-tenant quotas and real auth** (one API key per project) instead of one shared key.
- **Human review queue** for strings that failed validation twice, or that a second model flags.
- **Pagination** on `/keys`, which currently loads all active keys (fine up to ~10k).

## Layout

```
app/core/      pure logic: flatten, diff, placeholders, icu, batching, validate
app/llm/       Translator protocol, OpenAI + fake implementations, prompt
app/worker/    sync job, Redis lock
app/api/       projects/keys, jobs, export
app/web/       htmx UI
migrations/    Alembic
```
