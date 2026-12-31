"""Check that a citation is real: right source, right version, right place, exact quote.

This is plain Python on purpose. Whether a quote exists is a fact that code can
settle the same way every time, so no AI model gets a say in it.

What this cannot tell you is whether the quote *supports* a claim. "Passwords are
hashed" is a real quote that does not support "passwords are encrypted". That
judgement belongs to the Verifier agent.
"""

import re
import sqlite3
from dataclasses import dataclass
from enum import StrEnum

from database.database import get_section_text, get_source, list_section_names

# "the" can be found almost anywhere, so finding it proves nothing.
MIN_QUOTE_CHARS = 10
MAX_QUOTE_CHARS = 5000


class CitationStatus(StrEnum):
    QUOTE_FOUND = "quote_found"
    UNKNOWN_SOURCE = "unknown_source"
    WRONG_VERSION = "wrong_version"
    SECTION_NOT_FOUND = "section_not_found"
    BAD_QUOTE_LENGTH = "bad_quote_length"
    QUOTE_NOT_FOUND = "quote_not_found"


@dataclass(frozen=True)
class Citation:
    source_id: int
    version: str  # the version of the source that was read
    section: str  # "page 5" or "src/auth.js"
    quote: str
    near_line: int = 1  # if the quote appears more than once, prefer the one nearest here


@dataclass(frozen=True)
class CitationCheck:
    status: CitationStatus
    reason: str
    start_line: int | None = None  # where the quote is in the section, when found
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
    if source.version != citation.version:
        return CitationCheck(
            CitationStatus.WRONG_VERSION,
            "The citation refers to a different version of the source.",
        )
    text = get_section_text(connection, source.id, citation.section)
    if text is None:
        return CitationCheck(
            CitationStatus.SECTION_NOT_FOUND, f"The source has no {citation.section}."
        )
    if not MIN_QUOTE_CHARS <= len("".join(citation.quote.split())) <= MAX_QUOTE_CHARS:
        return CitationCheck(
            CitationStatus.BAD_QUOTE_LENGTH,
            f"A quote needs {MIN_QUOTE_CHARS} to {MAX_QUOTE_CHARS} characters, without spaces.",
        )

    lines = find_quote(text, citation.quote, citation.near_line)
    if lines:
        return CitationCheck(
            CitationStatus.QUOTE_FOUND, f"The quote is in {citation.section}.", *lines
        )
    return CitationCheck(CitationStatus.QUOTE_NOT_FOUND, f"The quote is not in {citation.section}.")


def sections_containing(connection: sqlite3.Connection, source_id: int, quote: str) -> list[str]:
    """Find where a misplaced quote really is. Slow for large sources, so only used on request."""
    return [
        name
        for name in list_section_names(connection, source_id)
        if find_quote(get_section_text(connection, source_id, name), quote)
    ]


def find_quote(text: str, quote: str, near_line: int = 1) -> tuple[int, int] | None:
    """Return the (first, last) line of the quote in the text, or None.

    The wording, capitals and punctuation must match. Only differences caused by
    page layout are forgiven: line breaks, words hyphenated across two lines, and
    curly versus straight quotation marks.
    """
    if not quote.strip():
        return None
    found = [
        (text.count("\n", 0, match.start()) + 1, text.count("\n", 0, match.end()) + 1)
        for match in _quote_pattern(quote).finditer(text)
    ]
    return min(found, key=lambda lines: abs(lines[0] - near_line), default=None)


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
