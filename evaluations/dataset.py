"""The questions, the documents they are about, and the answers we expect."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ingestion.document import Document, Section

FOLDER = Path(__file__).parent


@dataclass(frozen=True)
class Gold:
    """A place in the documents that answers the question."""

    section: str
    contains: str


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    question: str
    expect: Literal["answer", "abstain", "conflict"]
    evidence: list[Gold] = field(default_factory=list)
    must: list[str] = field(default_factory=list)  # patterns the answer has to contain
    must_not: list[str] = field(default_factory=list)  # patterns that show it is wrong


def load_cases() -> list[Case]:
    rows = json.loads((FOLDER / "dataset.json").read_text("utf-8"))
    return [
        Case(**{**row, "evidence": [Gold(**gold) for gold in row.get("evidence", [])]})
        for row in rows
    ]


def load_corpus() -> Document:
    """QuickBite, an invented project full of traps, as if it were a GitHub repository."""
    folder = FOLDER / "corpus"
    files = sorted(path for path in folder.rglob("*") if path.is_file())
    sections = [Section(p.relative_to(folder).as_posix(), p.read_text("utf-8")) for p in files]
    return Document("github", "quickbite", "", "built-in sample", sections)
