from fastapi.testclient import TestClient

from app.core.diff import source_hash
from app.main import app
from app.models import Key, Translation


def add_key(db, path, text, translations=()):
    key = Key(project_id=1, path=path, source_text=text, source_hash=source_hash(text))
    db.add(key)
    db.flush()
    for locale, status, h in translations:
        db.add(
            Translation(
                key_id=key.id,
                locale=locale,
                text=f"[{locale}] {text}",
                status=status,
                source_hash=h or key.source_hash,
            )
        )
    db.commit()
    return key


def test_requires_api_key(db):
    assert TestClient(app).get("/projects").status_code == 401
    assert TestClient(app).get("/healthz").status_code == 200


def test_create_project_validates_and_rejects_duplicates(client, project):
    assert project["coverage"]["fr"] == {"ok": 0, "stale": 0, "failed": 0, "missing": 0}
    assert (
        client.post("/projects", json={"slug": "demo", "target_locales": ["fr"]}).status_code == 409
    )
    assert client.post("/projects", json={"slug": "x", "target_locales": []}).status_code == 422
    assert (
        client.post("/projects", json={"slug": "ok", "target_locales": ["../etc"]}).status_code
        == 422
    )


def test_coverage_and_status_filter(client, project, db):
    add_key(db, "a", "Hello", [("fr", "ok", None), ("de", "failed", None)])
    add_key(db, "b", "Bye", [("fr", "ok", "old-hash")])  # stale in fr, missing in de

    cov = client.get("/projects/demo").json()["coverage"]
    assert cov["fr"] == {"ok": 1, "stale": 1, "failed": 0, "missing": 0}
    assert cov["de"] == {"ok": 0, "stale": 0, "failed": 1, "missing": 1}

    paths = lambda q: [k["path"] for k in client.get(f"/projects/demo/keys?{q}").json()]  # noqa: E731
    assert paths("status=stale&locale=fr") == ["b"]
    assert paths("status=failed") == ["a"]
    assert paths("") == ["a", "b"]
    assert client.get("/projects/demo/keys?locale=xx").status_code == 404


def test_patch_context_makes_translations_stale(client, project, db):
    key = add_key(db, "save", "Save", [("fr", "ok", None)])
    r = client.patch(f"/keys/{key.id}", json={"context": "button that saves a file"})
    assert r.json()["status"] == {"fr": "stale", "de": "missing"}
