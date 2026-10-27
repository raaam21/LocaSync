import pytest
from fastapi.testclient import TestClient

from app.core.flatten import flatten
from app.llm.fake import FakeTranslator
from app.main import app
from app.models import Job, Key
from app.worker import tasks
from app.worker.lock import lock_key, project_lock, redis

EN = {"home": {"title": "Welcome {name}", "cta": "Start"}, "bye": "Goodbye"}


@pytest.fixture
def fake(monkeypatch):
    t = FakeTranslator()
    monkeypatch.setattr(tasks, "get_translator", lambda: t)
    return t


@pytest.fixture(autouse=True)
def _clean_redis():
    redis.flushdb()


def run_sync(client, db, source):
    r = client.post("/projects/demo/sync", json=source)
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    tasks.run_job(job_id, flatten(source))  # run inline instead of via the RQ worker
    db.expire_all()
    return db.get(Job, job_id)


def test_sync_translates_everything_then_nothing(client, db, project, fake):
    job = run_sync(client, db, EN)
    assert job.status == "succeeded"
    assert job.stats["keys"] == {"new": 3, "changed": 0, "removed": 0}
    assert job.stats["locales"]["fr"]["translated"] == 3
    assert client.get("/projects/demo").json()["coverage"]["de"]["ok"] == 3

    fake.calls.clear()
    job = run_sync(client, db, EN)
    assert job.stats["keys"] == {"new": 0, "changed": 0, "removed": 0}
    assert fake.calls == []  # idempotent: no LLM calls on unchanged input


def test_sync_only_retranslates_changes_and_deactivates_removed(client, db, project, fake):
    run_sync(client, db, EN)
    fake.calls.clear()
    job = run_sync(client, db, {"home": {"title": "Hi {name}", "cta": "Start"}})
    assert job.stats["keys"] == {"new": 0, "changed": 1, "removed": 1}
    assert sorted(fake.calls) == [("de", ["home.title"]), ("fr", ["home.title"])]
    bye = db.query(Key).filter_by(path="bye").one()
    assert bye.is_active is False

    # A removed key coming back is reactivated, and its old translation is still valid.
    fake.calls.clear()
    run_sync(client, db, {**EN, "home": {"title": "Hi {name}", "cta": "Start"}})
    assert fake.calls == []


def test_provider_error_marks_batch_failed_and_job_partial(client, db, project, monkeypatch):
    class Boom:
        model = "boom"

        def translate(self, items, locale, brief):
            raise TimeoutError("upstream timed out")

    monkeypatch.setattr(tasks, "get_translator", lambda: Boom())
    job = run_sync(client, db, EN)
    assert job.status == "partial"
    keys = client.get("/projects/demo/keys?status=failed&locale=fr").json()
    assert len(keys) == 3
    assert "TimeoutError" in keys[0]["errors"]["fr"]


def test_sync_dedupes_active_job(client, project):
    first = client.post("/projects/demo/sync", json=EN).json()
    second = client.post("/projects/demo/sync", json={"other": "file"}).json()
    assert first["id"] == second["id"]


def test_sync_rejects_non_string_values(client, project):
    r = client.post("/projects/demo/sync", json={"a": {"n": 1}})
    assert r.status_code == 422
    assert "a.n" in r.json()["detail"]


def test_locked_project_fails_job(client, db, project, fake):
    job_id = client.post("/projects/demo/sync", json=EN).json()["id"]
    with project_lock(1) as acquired:
        assert acquired
        tasks.run_job(job_id, flatten(EN))
    db.expire_all()
    assert db.get(Job, job_id).status == "failed"
    assert fake.calls == []


def test_lock_release_only_deletes_own_token():
    with project_lock(7) as acquired:
        assert acquired
        redis.set(lock_key(7), "someone-else")  # our lock expired and was re-taken
    assert redis.get(lock_key(7)) == b"someone-else"


def test_invalid_translation_is_repaired(client, db, project, monkeypatch):
    fake = FakeTranslator(bad_attempts={"home.title": 1})  # first attempt drops {name}
    monkeypatch.setattr(tasks, "get_translator", lambda: fake)
    job = run_sync(client, db, EN)
    assert job.status == "succeeded"
    assert job.stats["locales"]["fr"]["repaired"] == 1
    assert ("fr", ["home.title"]) in fake.calls  # the repair call carried only the bad item


def test_unrepairable_translation_fails_then_retry_fixes_it(client, db, project, monkeypatch):
    fake = FakeTranslator(bad_attempts={"home.title": 2})  # both attempts drop {name}
    monkeypatch.setattr(tasks, "get_translator", lambda: fake)
    job = run_sync(client, db, EN)
    assert job.status == "partial"
    failed = client.get("/projects/demo/keys?status=failed&locale=fr").json()
    assert [k["path"] for k in failed] == ["home.title"]
    assert failed[0]["errors"]["fr"] == "missing `{name}`"

    r = client.post("/projects/demo/retry-failed")
    assert r.status_code == 202
    fake.calls.clear()
    tasks.run_job(r.json()["id"])  # third attempt per locale succeeds
    assert sorted(fake.calls) == [("de", ["home.title"]), ("fr", ["home.title"])]
    assert client.get(f"/jobs/{r.json()['id']}").json()["status"] == "succeeded"
    assert client.get("/projects/demo/keys?status=failed").json() == []


def test_repair_prompt_includes_specific_error():
    from app.llm.base import Brief, Item
    from app.llm.prompts import build_messages

    item = Item("Hi {name}", previous="Salut", errors=["missing `{name}`"])
    user = build_messages({"k": item}, "fr", Brief("en"))[1]["content"]
    assert "missing `{name}`" in user and "Salut" in user


def test_export_matches_source_shape_with_fallback(client, db, project, monkeypatch):
    fake = FakeTranslator(bad_attempts={"steps.[0]": 2})  # stays untranslated
    monkeypatch.setattr(tasks, "get_translator", lambda: fake)
    run_sync(client, db, {"steps": ["Step {n}", "Done"], "home": {"title": "Hi"}})

    r = client.get("/projects/demo/locales/fr.json")
    # [0] failed twice and had no earlier text -> source text, list stays length 2
    assert r.json() == {"steps": ["Step {n}", "[fr] Done"], "home": {"title": "[fr] Hi"}}
    assert client.get("/projects/demo/locales/en.json").json()["steps"][0] == "Step {n}"
    assert client.get("/projects/demo/locales/xx.json").status_code == 404

    etag = r.headers["etag"]
    assert (
        client.get("/projects/demo/locales/fr.json", headers={"If-None-Match": etag}).status_code
        == 304
    )


def test_ui_pages(client, db, project, fake):
    job = run_sync(client, db, EN)
    assert client.get("/ui/").status_code == 401  # needs Basic auth, not the API header
    ui = TestClient(app)
    ui.auth = ("", "test-key")
    assert "demo" in ui.get("/ui/").text
    page = ui.get("/ui/projects/demo?status=ok&locale=fr").text
    assert "[fr] Welcome {name}" in page
    status = ui.get(f"/ui/jobs/{job.id}?partial=1").text
    assert "succeeded" in status and "hx-trigger" not in status  # finished jobs stop polling
    r = ui.post("/ui/projects/demo/retry")
    assert r.headers["HX-Redirect"].startswith("/ui/jobs/")
