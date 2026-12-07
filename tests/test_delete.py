"""Deleting an uploaded bill through the API (integration: needs the compose database)."""

import pytest

from tests.fixtures.make_synthetic import make

pytestmark = pytest.mark.integration


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings

    for name in ("UPLOADS_DIR", "RESULTS_DIR", "CACHE_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    monkeypatch.setenv("LLM_PROVIDERS", "")
    monkeypatch.setenv("PROCESS_ON_START", "false")
    get_settings.cache_clear()
    from app.main import app

    with TestClient(app) as c:
        yield c, get_settings()
    get_settings.cache_clear()


def test_an_uploaded_bill_is_deleted_with_its_files(client, tmp_path):
    c, settings = client
    pdf = make(tmp_path / "delete_me.pdf", amount_due="12.34")  # unique content per run
    r = c.post("/api/documents", files={"file": ("delete_me.pdf", pdf.read_bytes(), "application/pdf")})
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    doc = c.get(f"/api/documents/{doc_id}").json()
    uploaded = list(settings.uploads_dir.rglob("*.pdf"))
    results = list(settings.results_dir.rglob("*.json"))
    assert uploaded and results and doc["source_file"] == "delete_me.pdf"

    assert c.delete(f"/api/documents/{doc_id}").status_code == 204
    assert c.get(f"/api/documents/{doc_id}").status_code == 404
    assert not any(p.exists() for p in uploaded + results)
    assert not any(settings.cache_dir.iterdir()) if settings.cache_dir.exists() else True
    listed = c.get("/api/documents").json()
    assert all(d.get("source_file") != "delete_me.pdf" for d in listed)  # no leftover 'failed' card
    assert c.delete(f"/api/documents/{doc_id}").status_code == 404


def test_a_sample_bill_is_not_deleted(client):
    c, _ = client
    samples = [d for d in c.get("/api/documents").json() if d.get("origin") == "samples" and d.get("id")]
    if not samples:
        pytest.skip("no sample bills in this database")
    r = c.delete(f"/api/documents/{samples[0]['id']}")
    assert r.status_code == 409 and "samples/" in r.json()["detail"]
    assert c.get(f"/api/documents/{samples[0]['id']}").status_code == 200
