from dataclasses import replace

import pytest

from database.database import create_workspace, delete_source
from retrieval.indexer import index_pdf
from verification.citation_checker import (
    Citation,
    CitationStatus,
    check_citation,
    find_quote,
)


@pytest.fixture
def source(connection, workspace, make_pdf):
    data = make_pdf("Introduction to the system", "Passwords are hashed\nusing bcrypt.")
    return index_pdf(connection, workspace.id, "spec.pdf", data)


@pytest.fixture
def good(source):
    return Citation(source.id, source.content_hash, 2, "hashed using bcrypt")


def test_accepts_a_real_quote_and_locates_it(connection, workspace, good):
    result = check_citation(connection, workspace.id, good)
    assert result.passed
    assert (result.start_line, result.end_line) == (1, 2)


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"source_id": 999}, CitationStatus.UNKNOWN_SOURCE),
        ({"content_hash": "0" * 64}, CitationStatus.WRONG_VERSION),
        ({"page_number": 3}, CitationStatus.PAGE_NOT_FOUND),
        ({"page_number": 0}, CitationStatus.PAGE_NOT_FOUND),
        ({"quote": "using"}, CitationStatus.QUOTE_TOO_SHORT),
        ({"quote": "   "}, CitationStatus.QUOTE_TOO_SHORT),
        ({"quote": "Passwords are encrypted"}, CitationStatus.QUOTE_NOT_FOUND),
    ],
)
def test_rejects_invented_citations(connection, workspace, good, change, status):
    result = check_citation(connection, workspace.id, replace(good, **change))
    assert result.status is status
    assert not result.passed


def test_wrong_page_is_rejected_but_says_where_the_quote_is(connection, workspace, good):
    result = check_citation(connection, workspace.id, replace(good, page_number=1))
    assert result.status is CitationStatus.QUOTE_NOT_FOUND
    assert "page 2" in result.reason


def test_cannot_cite_a_source_from_another_workspace(connection, good):
    other = create_workspace(connection, "Other")
    assert check_citation(connection, other.id, good).status is CitationStatus.UNKNOWN_SOURCE


def test_a_deleted_source_is_never_replaced_by_a_new_one(
    connection, workspace, source, good, make_pdf
):
    delete_source(connection, workspace.id, source.id)
    new = index_pdf(connection, workspace.id, "new.pdf", make_pdf("Something else"))
    assert new.id != source.id
    assert check_citation(connection, workspace.id, good).status is CitationStatus.UNKNOWN_SOURCE


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("checks the\n  user", "checks the user"),
        ("uses authen-\ntication here", "uses authentication here"),
        ("a server-\nside check", "a server-side check"),
        ("it’s “verified” now", 'it\'s "verified" now'),
        ("pages 3–5 only", "pages 3-5 only"),
        ("bcrypt.hash(password, 10);", "bcrypt.hash(password, 10)"),
    ],
)
def test_forgives_layout_differences(text, quote):
    assert find_quote(text, quote)


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("unauthenticated users", "authenticated users"),
        ("supports payments", "support payment"),
        ("costs 100 dollars", "costs 10 dollars"),
        ("the US market", "the us market"),
        ("is not verified", "is verified"),
        ("can not verify", "cannot verify"),
        ("a.b", "axb"),
    ],
)
def test_does_not_forgive_different_wording(text, quote):
    assert find_quote(text, quote) is None
