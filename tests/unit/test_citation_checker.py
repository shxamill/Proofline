from dataclasses import replace

import pytest

from database.database import create_workspace, delete_source
from ingestion.pdf_reader import read_pdf
from retrieval.indexer import index_document
from verification.citation_checker import (
    Citation,
    CitationStatus,
    check_citation,
    find_quote,
    sections_containing,
)


@pytest.fixture
def source(connection, workspace, make_pdf):
    data = make_pdf("Introduction to the system", "Passwords are hashed\nusing bcrypt.")
    return index_document(connection, workspace.id, read_pdf("spec.pdf", data))


@pytest.fixture
def good(source):
    return Citation(source.id, source.version, "page 2", "hashed using bcrypt")


def test_accepts_a_real_quote_and_locates_it(connection, workspace, good):
    result = check_citation(connection, workspace.id, good)
    assert result.passed
    assert (result.start_line, result.end_line) == (1, 2)


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"source_id": 999}, CitationStatus.UNKNOWN_SOURCE),
        ({"version": "0" * 64}, CitationStatus.WRONG_VERSION),
        ({"section": "page 3"}, CitationStatus.SECTION_NOT_FOUND),
        ({"section": ""}, CitationStatus.SECTION_NOT_FOUND),
        ({"quote": "using"}, CitationStatus.BAD_QUOTE_LENGTH),
        ({"quote": "   "}, CitationStatus.BAD_QUOTE_LENGTH),
        ({"quote": "x" * 5001}, CitationStatus.BAD_QUOTE_LENGTH),
        ({"quote": "Passwords are encrypted"}, CitationStatus.QUOTE_NOT_FOUND),
    ],
)
def test_rejects_invented_citations(connection, workspace, good, change, status):
    result = check_citation(connection, workspace.id, replace(good, **change))
    assert result.status is status
    assert not result.passed


def test_wrong_page_is_rejected_but_can_be_located(connection, workspace, source, good):
    result = check_citation(connection, workspace.id, replace(good, section="page 1"))
    assert result.status is CitationStatus.QUOTE_NOT_FOUND
    assert sections_containing(connection, source.id, good.quote) == ["page 2"]


def test_prefers_the_occurrence_nearest_to_the_evidence():
    text = "if (error) return;\n" * 9
    assert find_quote(text, "if (error) return;", near_line=6) == (6, 6)


def test_cannot_cite_a_source_from_another_workspace(connection, good):
    other = create_workspace(connection, "Other")
    assert check_citation(connection, other.id, good).status is CitationStatus.UNKNOWN_SOURCE


def test_a_deleted_source_is_never_replaced_by_a_new_one(
    connection, workspace, source, good, make_pdf
):
    delete_source(connection, workspace.id, source.id)
    new = index_document(connection, workspace.id, read_pdf("new.pdf", make_pdf("Something else")))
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
