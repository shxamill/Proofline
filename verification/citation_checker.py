"""Check that a citation is real: right source, right version, right page, exact quote.

This is plain Python on purpose. Whether a quote exists is a fact that code can
settle the same way every time, so no AI model gets a say in it.

What this cannot tell you is whether the quote *supports* a claim. "Passwords are
hashed" is a real quote that does not support "passwords are encrypted". That
judgement belongs to the Verifier agent, which comes later.
"""

import re
import sqlite3
from dataclasses import dataclass
from enum import StrEnum

from database.database import get_pages, get_source

# "the" can be found on almost any page, so finding it proves nothing.
MIN_QUOTE_CHARS = 10


class CitationStatus(StrEnum):
    QUOTE_FOUND = "quote_found"
    UNKNOWN_SOURCE = "unknown_source"
    WRONG_VERSION = "wrong_version"
    PAGE_NOT_FOUND = "page_not_found"
    QUOTE_TOO_SHORT = "quote_too_short"
    QUOTE_NOT_FOUND = "quote_not_found"


@dataclass(frozen=True)
class Citation:
    source_id: int
    content_hash: str  # the version of the file that was read
    page_number: int
    quote: str


@dataclass(frozen=True)
class CitationCheck:
    status: CitationStatus
    reason: str
    start_line: int | None = None  # where the quote is on the page, when found
    end_line: int | None = None

    @property
    def passed(self) -> bool:
        return self.status is CitationStatus.QUOTE_FOUND


def check_citation(
    connection: sqlite3.Connection, workspace_id: int, citation: Citation
) -> CitationCheck:
    source = get_source(connection, workspace_id, citation.source_id)
    if source is None:
        return CitationCheck(
            CitationStatus.UNKNOWN_SOURCE, "This source does not exist in the workspace."
        )
    if source.content_hash != citation.content_hash:
        return CitationCheck(
            CitationStatus.WRONG_VERSION, "The citation refers to a different version of the file."
        )

    pages = get_pages(connection, source.id)
    if citation.page_number not in pages:
        return CitationCheck(
            CitationStatus.PAGE_NOT_FOUND,
            f"The source has {len(pages)} pages, so page {citation.page_number} does not exist.",
        )
    if len("".join(citation.quote.split())) < MIN_QUOTE_CHARS:
        return CitationCheck(
            CitationStatus.QUOTE_TOO_SHORT,
            f"A quote needs at least {MIN_QUOTE_CHARS} characters to be meaningful evidence.",
        )

    lines = find_quote(pages[citation.page_number], citation.quote)
    if lines:
        return CitationCheck(
            CitationStatus.QUOTE_FOUND, f"The quote is on page {citation.page_number}.", *lines
        )

    reason = f"The quote is not on page {citation.page_number}."
    elsewhere = [str(number) for number, text in pages.items() if find_quote(text, citation.quote)]
    if elsewhere:
        reason += f" It does appear on page {', '.join(elsewhere)}."
    return CitationCheck(CitationStatus.QUOTE_NOT_FOUND, reason)


def find_quote(text: str, quote: str) -> tuple[int, int] | None:
    """Return the (first, last) line of the quote in the text, or None.

    The wording, capitals and punctuation must match. Only differences caused by
    page layout are forgiven: line breaks, words hyphenated across two lines, and
    curly versus straight quotation marks.
    """
    match = _quote_pattern(quote).search(text)
    if not match:
        return None
    return text.count("\n", 0, match.start()) + 1, text.count("\n", 0, match.end()) + 1


# Characters that mean the same thing but that PDFs and people type differently.
_LOOKALIKES = ("'‘’", '"“”', "-‐‑–—−")
_LINE_END_HYPHEN = r"(?:[-‐\u00ad]\n)?"


def _quote_pattern(quote: str) -> re.Pattern:
    words = [_word_pattern(word) for word in quote.split()]
    # The outer checks stop "authenticated users" from matching inside
    # "unauthenticated users", which says the opposite.
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)")


def _word_pattern(word: str) -> str:
    pattern = ""
    for previous, character in zip(" " + word, word, strict=False):
        if previous.isalpha() and character.isalpha():
            pattern += _LINE_END_HYPHEN
        group = next((g for g in _LOOKALIKES if character in g), None)
        pattern += f"[{re.escape(group)}]" if group else re.escape(character)
        if group and "-" in group:
            pattern += r"\n?"  # "server-side" may be broken after its own hyphen
    return pattern
