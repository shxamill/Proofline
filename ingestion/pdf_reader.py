"""Turn an uploaded PDF into page-numbered text.

Page numbers are kept from the very first step because every citation Proofline
makes later has to point back to one.
"""

import hashlib
import re
from pathlib import PurePath

import pymupdf

from ingestion.document import Document, Section, SourceError, clean_text

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_PAGES = 1000
# A small PDF can decompress into an enormous amount of text, so cap that too.
MAX_TEXT_CHARS = 10_000_000

# By default PyMuPDF keeps ligatures, so "file" can come out as "ﬁle" and never match a search.
_TEXT_FLAGS = pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_LIGATURES


def read_pdf(filename: str, data: bytes) -> Document:
    """Validate a PDF and extract the text of every page, including empty ones."""
    if len(data) > MAX_FILE_BYTES:
        raise SourceError(f"The file is larger than {MAX_FILE_BYTES // 1024**2} MB.")
    if b"%PDF-" not in data[:1024]:
        raise SourceError("This is not a PDF file.")

    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise SourceError("The PDF is password-protected.")
            if pdf.page_count > MAX_PAGES:
                raise SourceError(f"The PDF has more than {MAX_PAGES} pages.")
            pages = _extract_pages(pdf)
    except SourceError:
        raise
    except Exception as error:  # MuPDF raises many different types for damaged files
        raise SourceError("The PDF is damaged and could not be read.") from error

    empty = [page.name for page in pages if not page.text]
    if len(empty) == len(pages):
        raise SourceError("No text found. This may be a scanned PDF, which needs OCR.")
    return Document(
        kind="pdf",
        name=_display_name(filename),
        origin="",
        version=hashlib.sha256(data).hexdigest(),
        sections=pages,
        warning=f"No text could be read on {', '.join(empty)}." if empty else "",
    )


def _extract_pages(pdf: pymupdf.Document) -> list[Section]:
    pages = []
    total_chars = 0
    for number, page in enumerate(pdf, start=1):
        # Each block is roughly one paragraph. A blank line between blocks
        # lets the chunker see where paragraphs begin and end.
        blocks = page.get_text("blocks", flags=_TEXT_FLAGS)
        paragraphs = [_tidy(block[4]) for block in blocks if block[6] == 0]  # 0 means text
        text = "\n\n".join(paragraph for paragraph in paragraphs if paragraph)
        total_chars += len(text)
        if total_chars > MAX_TEXT_CHARS:
            raise SourceError("The PDF contains too much text.")
        pages.append(Section(f"page {number}", text))
    return pages


def _tidy(text: str) -> str:
    return "\n".join(line.rstrip() for line in clean_text(text).splitlines()).strip()


def _display_name(filename: str) -> str:
    """The name is only ever shown, never opened, but keep it to one tidy line."""
    name = PurePath(filename.replace("\\", "/")).name
    return re.sub(r"[\x00-\x1f\x7f]", "", name)[:200] or "untitled.pdf"
