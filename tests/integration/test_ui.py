"""Drive the real screen without a browser."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from database.database import connect, create_workspace, list_workspaces
from retrieval.indexer import index_pdf

UI = Path(__file__).parents[2] / "app" / "ui.py"


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "ui.db"
    monkeypatch.setenv("PROOFLINE_DB", str(path))
    return path


@pytest.fixture
def app(database, make_pdf):
    with connect(database) as connection:
        workspace = create_workspace(connection, "Audit")
        pages = ("Passwords are hashed using bcrypt.", "![x](https://evil.example/x.png)")
        index_pdf(connection, workspace.id, "spec.pdf", make_pdf(*pages))
    app = AppTest.from_file(UI, default_timeout=30).run()
    assert not app.exception
    return app


def button(app, label):
    return next(b for b in app.button if b.label == label)


def test_create_the_first_workspace(database):
    app = AppTest.from_file(UI, default_timeout=30).run()
    app.text_input[0].input("My audit")
    button(app, "Create workspace").click().run()
    assert not app.exception
    assert app.selectbox(key="workspace").value.name == "My audit"


def test_search_shows_the_passage_and_the_missing_words(app):
    app.text_input(key="question").input("bcrypt or argon2?").run()
    assert "argon2" in app.warning[0].value
    assert "Passwords are hashed using bcrypt." in [text.value for text in app.text]


def test_citation_check(app):
    app.text_area(key="cite_quote").input("hashed using bcrypt")
    button(app, "Check citation").click().run()
    assert "on page 1" in app.success[0].value

    app.text_area(key="cite_quote").input("encrypted using bcrypt")
    button(app, "Check citation").click().run()
    assert "rejected" in app.error[0].value


def test_document_text_is_never_rendered_as_markdown(app):
    app.text_input(key="question").input("evil").run()
    assert any("evil.example" in text.value for text in app.text)
    assert not any("evil.example" in markdown.value for markdown in app.markdown)


def test_delete_workspace(app, database):
    button(app, "Delete permanently").click().run()
    assert not app.exception
    with connect(database) as connection:
        assert list_workspaces(connection) == []
