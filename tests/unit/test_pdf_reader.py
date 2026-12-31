import pymupdf
import pytest

from ingestion import pdf_reader
from ingestion.document import SourceError
from ingestion.pdf_reader import read_pdf


def test_keeps_page_numbers_including_empty_pages(make_pdf):
    document = read_pdf("a.pdf", make_pdf("First page", "", "Third page"))
    assert [(page.name, page.text) for page in document.sections] == [
        ("page 1", "First page"),
        ("page 2", ""),
        ("page 3", "Third page"),
    ]
    assert document.warning == "No text could be read on page 2."


def test_separates_paragraphs_with_a_blank_line(make_pdf):
    [page] = read_pdf("a.pdf", make_pdf("First paragraph.\n\nSecond paragraph.")).sections
    assert page.text == "First paragraph.\n\nSecond paragraph."


def test_version_changes_with_the_content(make_pdf):
    first = read_pdf("a.pdf", make_pdf("Version 1"))
    second = read_pdf("a.pdf", make_pdf("Version 2"))
    assert first.version != second.version


def test_rejects_files_that_are_not_pdfs():
    with pytest.raises(SourceError, match="not a PDF"):
        read_pdf("a.pdf", b"<html>hello</html>")


def test_rejects_damaged_files():
    with pytest.raises(SourceError):
        read_pdf("a.pdf", b"%PDF-1.7\nthis is not really a PDF")


def test_rejects_password_protected_files(make_pdf):
    data = make_pdf(
        "Secret", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user", owner_pw="owner"
    )
    with pytest.raises(SourceError, match="password"):
        read_pdf("a.pdf", data)


def test_explains_when_there_is_no_text(make_pdf):
    with pytest.raises(SourceError, match="OCR"):
        read_pdf("a.pdf", make_pdf(""))


@pytest.mark.parametrize("limit", ["MAX_FILE_BYTES", "MAX_PAGES", "MAX_TEXT_CHARS"])
def test_enforces_size_limits(make_pdf, monkeypatch, limit):
    data = make_pdf("Some text", "More text")
    monkeypatch.setattr(pdf_reader, limit, 1)
    with pytest.raises(SourceError, match="larger than|more than|too much"):
        read_pdf("a.pdf", data)
