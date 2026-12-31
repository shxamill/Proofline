"""Drive the real screen, connected to the real backend, without a browser."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from agents.orchestrator import run_investigation
from app import client as ui_client
from app import main
from database.database import connect, create_workspace, list_workspaces
from database.investigations import create_investigation
from ingestion.document import Document, Section
from retrieval.indexer import index_document
from tests.scripted_model import ScriptedModel, finding, findings, plan, review, verdict

UI = Path(__file__).parents[2] / "app" / "ui.py"
IMAGE = "![x](https://evil.example/x.png)"


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFLINE_DB", str(tmp_path / "ui.db"))
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as test_client:

        class Unclosed:  # the screen opens a client per request; the test shares one
            def __enter__(self):
                return test_client

            def __exit__(self, *args):
                return False

        monkeypatch.setattr(ui_client, "http_client", Unclosed)
        yield


@pytest.fixture
def workspace_id(backend):
    with connect() as connection:
        workspace = create_workspace(connection, "Audit")
        sections = [
            Section("page 1", "Passwords are hashed using bcrypt."),
            Section("page 2", IMAGE),
        ]
        index_document(
            connection, workspace.id, Document("pdf", "spec.pdf", "", "v1", sections, "No page 3.")
        )
        return workspace.id


def open_app():
    app = AppTest.from_file(UI, default_timeout=30).run()
    assert not app.exception
    return app


def button(app, label):
    return next(b for b in app.button if b.label == label)


def texts(app):
    return "\n".join(element.value for element in app.text)


def investigate(workspace_id, question, model):
    with connect() as connection:
        investigation_id = create_investigation(connection, workspace_id, question)
    run_investigation(investigation_id, model)


def test_create_the_first_workspace(backend):
    app = open_app()
    app.text_input[0].input("My audit")
    button(app, "Create workspace").click().run()
    assert not app.exception
    assert app.selectbox(key="workspace").value["name"] == "My audit"


def test_says_so_when_the_backend_is_not_running(monkeypatch):
    monkeypatch.setenv("PROOFLINE_API", "http://127.0.0.1:9")
    assert "python -m app" in open_app().error[0].value


def test_a_missing_key_is_explained(workspace_id, monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    app = open_app()
    assert "aistudio.google.com" in app.warning[0].value
    assert button(app, "Investigate").disabled


def test_search_shows_the_passage_and_the_missing_words(workspace_id):
    app = open_app()
    app.text_input(key="question").input("bcrypt or argon2?").run()
    assert any("argon2" in warning.value for warning in app.warning)
    assert "spec.pdf · page 1 · Line 1" in texts(app)


def test_citation_check(workspace_id):
    app = open_app()
    app.text_area(key="cite_quote").input("hashed using bcrypt")
    button(app, "Check citation").click().run()
    assert "Line 1." in app.success[0].value

    app.text_area(key="cite_quote").input("encrypted using bcrypt")
    button(app, "Check citation").click().run()
    assert app.error[0].value == "Citation rejected."


def test_a_report_shows_findings_rejections_and_the_timeline(workspace_id):
    model = ScriptedModel(
        replies={
            "plan": [plan("bcrypt")],
            "collect": ["DONE"],
            "write": [
                findings(
                    finding(f"Hashed with bcrypt. {IMAGE}", ("E1", "hashed using bcrypt")),
                    finding("Invented.", ("E1", "this is not in the source")),
                )
            ],
            "verify": [review(verdict(1, "SUPPORTED"))],
        },
        requests=[],
    )
    investigate(workspace_id, f"Is it safe? {IMAGE}", model)
    app = open_app()
    assert "Supported." in app.success[0].value
    assert "Invented." in texts(app)
    assert "spec.pdf: No page 3." in texts(app)
    assert "spec.pdf · page 1 · Line 1" in texts(app)
    assert {metric.label: metric.value for metric in app.metric}["Investigations"] == "1"
    assert any("Citation checker" in str(table.value) for table in app.dataframe)
    # Neither the question, the claims nor the source may be rendered as Markdown.
    assert IMAGE in texts(app)
    assert not any("evil.example" in element.value for element in app.markdown)


def test_an_unanswered_question_is_not_dressed_up(workspace_id):
    model = ScriptedModel(replies={"plan": [plan("quantum")], "collect": ["DONE"]}, requests=[])
    investigate(workspace_id, "How many users are registered?", model)
    app = open_app()
    assert "Not found." in app.info[0].value
    assert "does not mean the answer is no" in app.info[0].value


def test_delete_workspace(workspace_id):
    app = open_app()
    button(app, "Delete permanently").click().run()
    assert not app.exception
    with connect() as connection:
        assert list_workspaces(connection) == []
