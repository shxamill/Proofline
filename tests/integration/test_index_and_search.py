import pytest

from database.database import (
    create_workspace,
    delete_source,
    delete_workspace,
    list_section_names,
    list_sources,
)
from ingestion.document import Document, Section
from ingestion.pdf_reader import read_pdf
from retrieval.indexer import DuplicateSourceError, index_document
from retrieval.search import search
from verification.citation_checker import Citation, check_citation

PAGES = (
    "Overview\n\nThe food delivery application lets customers order meals online.",
    "Storage\n\nUser records are kept in MongoDB.\n\nPasswords are hashed using bcrypt.",
    "Payments\n\nAn order is marked paid after Stripe confirms the checkout session.",
    "Roadmap\n\nPush notifications are planned for the next release.",
)


@pytest.fixture
def source(connection, workspace, make_pdf):
    return index_document(connection, workspace.id, read_pdf("spec.pdf", make_pdf(*PAGES)))


@pytest.mark.parametrize(
    ("question", "page"),
    [
        ("Which database holds the user records?", 2),
        ("How does the application hash a password?", 2),
        ("When is an order marked as paid?", 3),
        ("What is planned for the next release?", 4),
    ],
)
def test_finds_the_right_page(connection, workspace, source, question, page):
    assert search(connection, workspace.id, question).hits[0].section == f"page {page}"


def test_search_hits_can_be_cited(connection, workspace, source):
    hits = search(connection, workspace.id, "order payment passwords release").hits
    assert hits
    for hit in hits:
        citation = Citation(hit.source_id, source.version, hit.section, hit.text)
        assert check_citation(connection, workspace.id, citation).passed


def test_reports_words_that_appear_nowhere(connection, workspace, source):
    result = search(connection, workspace.id, "How many customers are registered?")
    assert result.missing_terms == ("many", "registered")
    assert result.hits[0].matched_terms == ("customers",)


def test_finds_words_split_across_two_lines(connection, workspace, make_pdf):
    text = "Every login needs authen-\ntication first."
    index_document(connection, workspace.id, read_pdf("split.pdf", make_pdf(text)))
    [hit] = search(connection, workspace.id, "authentication").hits
    assert hit.text == text, "the evidence itself is not rewritten"


def test_finds_code_by_the_words_inside_names(connection, workspace):
    code = "function verifyPayment(orderId) {\n  return checkSession(orderId);\n}"
    files = [Section("src/orderController.js", code), Section("src/menu.js", "const menu = [];")]
    repository = Document("github", "me/shop", "https://github.com/me/shop", "a" * 40, files)
    index_document(connection, workspace.id, repository)
    for question in ("payment", "verifyPayment", "controller"):
        [hit] = search(connection, workspace.id, question).hits
        assert (hit.section, hit.text) == ("src/orderController.js", code)


def test_returns_nothing_when_nothing_matches(connection, workspace, source):
    assert search(connection, workspace.id, "quantum chromodynamics").hits == []


def test_limits_the_number_of_hits(connection, workspace, source):
    question = "application order passwords release"
    assert len(search(connection, workspace.id, question).hits) == 4
    assert len(search(connection, workspace.id, question, limit=2).hits) == 2


def test_workspaces_do_not_see_each_other(connection, source):
    other = create_workspace(connection, "Other")
    result = search(connection, other.id, "MongoDB")
    assert result.hits == []
    assert result.missing_terms == ("mongodb",)


def test_rejects_the_same_file_twice(connection, workspace, make_pdf):
    data = make_pdf("Some text")
    index_document(connection, workspace.id, read_pdf("spec.pdf", data))
    with pytest.raises(DuplicateSourceError):
        index_document(connection, workspace.id, read_pdf("copy.pdf", data))
    assert len(list_sources(connection, workspace.id)) == 1


def test_deleting_a_source_removes_it_from_search(connection, workspace, source):
    delete_source(connection, workspace.id, source.id)
    assert search(connection, workspace.id, "MongoDB").hits == []
    assert list_section_names(connection, source.id) == []


def test_deleting_a_workspace_leaves_nothing_behind(connection, workspace, source, tmp_path):
    assert b"MongoDB" in (tmp_path / "test.db").read_bytes()
    delete_workspace(connection, workspace.id)
    for table in ("workspaces", "sources", "sections", "chunks"):
        assert connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0  # noqa: S608
    contents = (tmp_path / "test.db").read_bytes().lower()
    assert b"mongodb" not in contents
    assert b"bcrypt" not in contents
