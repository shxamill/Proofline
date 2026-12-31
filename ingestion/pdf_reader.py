"""Turn an uploaded PDF into page-numbered text.

Page numbers are kept from the very first step because every citation Proofline
makes later has to point back to one.
"""

import hashlib
import re
from dataclasses import dataclass

import pymupdf

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_PAGES = 1000
# A small PDF can decompress into an enormous amount of text, so cap that too.
MAX_TEXT_CHARS = 10_000_000

# By default PyMuPDF keeps ligatures, so "file" can come out as "ﬁle" and never match a search.
_TEXT_FLAGS = pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_LIGATURES
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class PdfError(ValueError):
    """The file cannot be used as a source. The message is safe to show to the user."""


@dataclass(frozen=True)
class Page:
    number: int  # 1-based position in the file, as shown by a PDF viewer
    text: str


@dataclass(frozen=True)
class PdfDocument:
    content_hash: str
    pages: list[Page]


def read_pdf(data: bytes) -> PdfDocument:
    """Validate a PDF and extract the text of every page, including empty ones."""
    if len(data) > MAX_FILE_BYTES:
        raise PdfError(f"The file is larger than {MAX_FILE_BYTES // 1024**2} MB.")
    if b"%PDF-" not in data[:1024]:
        raise PdfError("This is not a PDF file.")

    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise PdfError("The PDF is password-protected.")
            if document.page_count > MAX_PAGES:
                raise PdfError(f"The PDF has more than {MAX_PAGES} pages.")
            pages = _extract_pages(document)
    except PdfError:
        raise
    except Exception as error:  # MuPDF raises many different types for damaged files
        raise PdfError("The PDF is damaged and could not be read.") from error

    if not any(page.text for page in pages):
        raise PdfError("No text found. This may be a scanned PDF, which needs OCR.")
    return PdfDocument(content_hash=hashlib.sha256(data).hexdigest(), pages=pages)


def _extract_pages(document: pymupdf.Document) -> list[Page]:
    pages = []
    total_chars = 0
    for number, page in enumerate(document, start=1):
        # Each block is roughly one paragraph. A blank line between blocks
        # lets the chunker see where paragraphs begin and end.
        blocks = page.get_text("blocks", flags=_TEXT_FLAGS)
        paragraphs = [_clean(block[4]) for block in blocks if block[6] == 0]  # 0 means text
        text = "\n\n".join(paragraph for paragraph in paragraphs if paragraph)
        total_chars += len(text)
        if total_chars > MAX_TEXT_CHARS:
            raise PdfError("The PDF contains too much text.")
        pages.append(Page(number, text))
    return pages


def _clean(text: str) -> str:
    text = _CONTROL_CHARS.sub("", text)
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()
