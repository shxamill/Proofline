import pymupdf
import pytest

from ingestion import pdf_reader
from ingestion.pdf_reader import PdfError, read_pdf


def test_keeps_page_numbers_including_empty_pages(make_pdf):
    document = read_pdf(make_pdf("First page", "", "Third page"))
    assert [(page.number, page.text) for page in document.pages] == [
        (1, "First page"),
        (2, ""),
        (3, "Third page"),
    ]


def test_separates_paragraphs_with_a_blank_line(make_pdf):
    [page] = read_pdf(make_pdf("First paragraph.\n\nSecond paragraph.")).pages
    assert page.text == "First paragraph.\n\nSecond paragraph."


def test_hash_changes_with_the_content(make_pdf):
    assert (
        read_pdf(make_pdf("Version 1")).content_hash != read_pdf(make_pdf("Version 2")).content_hash
    )


def test_rejects_files_that_are_not_pdfs():
    with pytest.raises(PdfError, match="not a PDF"):
        read_pdf(b"<html>hello</html>")


def test_rejects_damaged_files():
    with pytest.raises(PdfError):
        read_pdf(b"%PDF-1.7\nthis is not really a PDF")


def test_rejects_password_protected_files(make_pdf):
    data = make_pdf(
        "Secret", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user", owner_pw="owner"
    )
    with pytest.raises(PdfError, match="password"):
        read_pdf(data)


def test_explains_when_there_is_no_text(make_pdf):
    with pytest.raises(PdfError, match="OCR"):
        read_pdf(make_pdf(""))


@pytest.mark.parametrize("limit", ["MAX_FILE_BYTES", "MAX_PAGES", "MAX_TEXT_CHARS"])
def test_enforces_size_limits(make_pdf, monkeypatch, limit):
    data = make_pdf("Some text", "More text")
    monkeypatch.setattr(pdf_reader, limit, 1)
    with pytest.raises(PdfError, match="larger than|more than|too much"):
        read_pdf(data)
