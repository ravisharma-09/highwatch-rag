"""API contract tests: local-folder connector over the sample data, fake LLM."""
import time

import pytest
from fastapi.testclient import TestClient

from app import config, rag
from app.api import routes
from app.connectors.drive import LocalFolderConnector
from app.main import app
from app.search.vector_store import VectorStore


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(routes, "_store", VectorStore(tmp_path))
    monkeypatch.setattr(routes, "get_connector", lambda: LocalFolderConnector("sample_data/drive_upload"))
    monkeypatch.setattr(rag, "_llm", lambda m: "Customers may request a refund within 14 days of delivery. [1]")
    rag._cache.clear()
    return TestClient(app)


def test_ask_before_sync_and_validation(client):
    assert client.post("/ask", json={"query": "refund?"}).status_code == 409
    assert client.post("/ask", json={"query": ""}).status_code == 422
    assert client.post("/ask", json={}).status_code == 422


def test_sync_then_ask(client):
    r = client.post("/sync-drive").json()
    assert len(r["added"]) == 8 and r["chunks"] > 0
    skipped = {s["file"]: s["reason"] for s in r["skipped"]}
    assert "password-protected" in skipped["Edge_Cases/Board_Minutes_Locked.pdf"]
    assert "excluded" in skipped["Restricted/Leadership_Compensation.txt"]
    a = client.post("/ask", json={"query": "What is our refund policy?"}).json()
    assert a["sources"] == ["Refund_Policy.pdf"] and "14 days" in a["answer"]
    assert len(client.get("/documents").json()) == 8


def test_background_sync(client):
    job = client.post("/sync-drive?background=true").json()
    for _ in range(100):
        status = client.get(job["status_url"]).json()
        if status["status"] != "running":
            break
        time.sleep(0.1)
    assert status["status"] == "done" and status["report"]["documents"] == 8
    assert client.get("/sync-drive/nope").status_code == 404
