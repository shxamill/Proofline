"""The common shape every source is turned into, whatever it was to begin with."""

import re
from dataclasses import dataclass
from typing import Literal

SourceKind = Literal["pdf", "github", "web"]

# Everything except tab and newline.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class SourceError(ValueError):
    """The source cannot be used. The message is safe to show to the user."""


@dataclass(frozen=True)
class Section:
    """A part of a source that a citation can point to: a PDF page or a file."""

    name: str  # "page 5" or "src/auth.js"
    text: str


@dataclass(frozen=True)
class Document:
    kind: SourceKind
    name: str
    origin: str  # where it came from; empty for an uploaded file
    version: str  # fingerprint of the content, or the Git commit
    sections: list[Section]
    warning: str = ""  # anything that could not be read


def clean_text(text: str) -> str:
    """Remove invisible characters without changing which line anything is on."""
    return _CONTROL_CHARS.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
