import io
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import main
from database.database import connect
from database.investigations import create_investigation
from ingestion.document import Document, Section

LOCAL = "http://127.0.0.1:8000"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFLINE_DB", str(tmp_path / "api.db"))
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    monkeypatch.delenv("PROOFLINE_MODEL", raising=False)
    with TestClient(main.app, base_url=LOCAL) as client:
        yield client


@pytest.fixture
def workspace(client):
    return f"/workspaces/{client.post('/workspaces', json={'name': 'Audit'}).json()['id']}"


@pytest.fixture
def source(client, workspace, make_pdf):
    data = make_pdf("Overview of the system", "Passwords are hashed using bcrypt.")
    response = client.post(f"{workspace}/sources/pdf", files={"file": ("spec.pdf", data)})
    assert response.status_code == 201
    return response.json()


def test_read_search_and_check(client, workspace, source):
    path = f"{workspace}/sources/{source['id']}"
    assert client.get(f"{path}/sections").json() == ["page 1", "page 2"]
    assert "bcrypt" in client.get(f"{path}/section", params={"name": "page 2"}).json()["text"]
    hits = client.get(f"{workspace}/search", params={"q": "bcrypt"}).json()["hits"]
    assert hits[0]["section"] == "page 2"

    body = {"source_id": source["id"], "section": "page 1", "quote": "hashed using bcrypt"}
    result = client.post(f"{workspace}/citations/check", json=body).json()
    assert (result["passed"], result["found_in"]) == (False, ["page 2"])


def test_requests_at_the_same_time(client, workspace, source):
    # As with two browser tabs. FastAPI may then switch threads in the middle of a request.
    with ThreadPoolExecutor(20) as pool:
        replies = list(pool.map(lambda _: client.get(f"{workspace}/sources"), range(100)))
    assert {reply.status_code for reply in replies} == {200}


def test_add_a_repository_and_a_web_page(client, workspace, monkeypatch):
    def reader(kind):
        return lambda url: Document(kind, "name", url, kind, [Section("a.py", "text")])

    monkeypatch.setattr(main, "read_github", reader("github"))
    monkeypatch.setattr(main, "read_web", reader("web"))
    for kind in ("github", "web"):
        response = client.post(f"{workspace}/sources/{kind}", json={"url": "https://x.example"})
        assert (response.status_code, response.json()["kind"]) == (201, kind)
    response = client.post(f"{workspace}/sources/web", json={"url": "https://x.example"})
    assert response.status_code == 409


def test_problems_are_explained(client, workspace, source):
    bad = client.post(f"{workspace}/sources/pdf", files={"file": ("a.pdf", b"hello")})
    assert (bad.status_code, bad.json()["detail"]) == (422, "This is not a PDF file.")
    assert client.post("/workspaces", json={"name": " "}).status_code == 422
    assert client.post("/workspaces", json={"name": "Audit"}).status_code == 422
    assert client.get("/workspaces/99/sources").status_code == 404
    assert client.get(f"{workspace}/sources/99/sections").status_code == 404
    assert client.get(f"{workspace}/investigations/99").status_code == 404


def test_another_workspace_cannot_reach_a_source(client, workspace, source):
    other = f"/workspaces/{client.post('/workspaces', json={'name': 'Other'}).json()['id']}"
    path = f"{other}/sources/{source['id']}"
    assert client.get(f"{path}/sections").status_code == 404
    assert client.delete(path).status_code == 404
    body = {"source_id": source["id"], "section": "page 1", "quote": "Overview of the system"}
    assert client.post(f"{other}/citations/check", json=body).status_code == 404


def test_an_investigation_runs_in_the_background(client, workspace, source, monkeypatch):
    started = []
    monkeypatch.setattr(main, "run_investigation", started.append)
    response = client.post(f"{workspace}/investigations", json={"question": "Is it safe?"})
    assert response.status_code == 202
    investigation_id = response.json()["id"]
    main.app.state.worker.submit(lambda: None).result(timeout=5)
    assert started == [investigation_id]
    path = f"{workspace}/investigations/{investigation_id}"
    assert client.get(path).json()["status"] == "queued"
    assert client.delete(path).status_code == 409


def test_investigations_need_a_key_and_a_source(client, workspace, monkeypatch, make_pdf):
    ask = {"question": "Is it safe?"}
    response = client.post(f"{workspace}/investigations", json=ask)
    assert (response.status_code, "source" in response.json()["detail"]) == (409, True)
    monkeypatch.delenv("GOOGLE_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = client.post(f"{workspace}/investigations", json=ask)
    assert (response.status_code, "API key" in response.json()["detail"]) == (409, True)


def test_a_restart_ends_unfinished_investigations(tmp_path, monkeypatch, client, workspace):
    with connect() as connection:
        investigation_id = create_investigation(connection, 1, "Left behind?")
    with TestClient(main.app, base_url=LOCAL) as restarted:
        report = restarted.get(f"{workspace}/investigations/{investigation_id}").json()
    assert report["status"] == "failed"
    assert "closed before this finished" in report["note"]


def test_other_websites_cannot_use_the_backend(client):
    body = {"json": {"name": "Evil"}}
    for origin in ("https://evil.example", "null", "http://127.0.0.1:9999"):
        response = client.post("/workspaces", headers={"Origin": origin}, **body)
        assert response.status_code == 403
    # DNS rebinding: a hostile name that was made to point at 127.0.0.1.
    assert client.get("/workspaces", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/workspaces").json() == []
    assert client.post("/workspaces", headers={"Origin": LOCAL}, **body).status_code == 201


def test_oversized_uploads_are_refused_before_reading(client, workspace, monkeypatch):
    monkeypatch.setattr(main, "MAX_BODY_BYTES", 100)
    files = {"file": ("a.pdf", io.BytesIO(b"x" * 1000))}
    assert client.post(f"{workspace}/sources/pdf", files=files).status_code == 413
    chunked = client.post(f"{workspace}/sources/pdf", content=iter([b"x" * 1000]))
    assert chunked.status_code == 411
