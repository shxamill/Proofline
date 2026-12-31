"""Split a document into chunks and store everything needed to search and cite it."""

import re
import sqlite3
from dataclasses import dataclass

from database.database import Source, get_source
from ingestion.chunker import Chunk, chunk_text
from ingestion.document import Document, Section

_PROSE_FILES = (".md", ".mdx", ".rst", ".txt", ".adoc")


@dataclass(frozen=True)
class ChunkSizes:
    """In tokens. See docs/evaluation.md for how these were chosen."""

    prose: int = 500
    prose_overlap: int = 80
    code: int = 250
    code_overlap: int = 40


class DuplicateSourceError(ValueError):
    """The same version of this source is already in the workspace."""


def index_document(
    connection: sqlite3.Connection,
    workspace_id: int,
    document: Document,
    sizes: ChunkSizes = ChunkSizes(),  # noqa: B008 - it cannot be changed, so sharing it is safe
) -> Source:
    """Add a document to a workspace. Either all of it is stored or none of it."""
    is_repository = document.kind == "github"
    try:
        with connection:  # one transaction
            source_id = connection.execute(
                "INSERT INTO sources (workspace_id, kind, name, origin, version, warning)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    workspace_id,
                    document.kind,
                    document.name,
                    document.origin,
                    document.version,
                    document.warning,
                ),
            ).lastrowid
            for section in document.sections:
                section_id = connection.execute(
                    "INSERT INTO sections (source_id, name, text) VALUES (?, ?, ?)",
                    (source_id, section.name, section.text),
                ).lastrowid
                connection.executemany(
                    "INSERT INTO chunks (section_id, start_line, end_line, text, search_aid)"
                    " VALUES (?, ?, ?, ?, ?)",
                    [
                        (
                            section_id,
                            chunk.start_line,
                            chunk.end_line,
                            chunk.text,
                            _search_aid(section, chunk.text, is_repository),
                        )
                        for chunk in _chunk(section, is_repository, sizes)
                    ],
                )
    except sqlite3.IntegrityError as error:
        if "sources.version" in str(error):
            raise DuplicateSourceError("This exact version is already in the workspace.") from error
        raise
    return get_source(connection, workspace_id, source_id)


def _chunk(section: Section, is_repository: bool, sizes: ChunkSizes) -> list[Chunk]:
    if is_repository and not section.name.lower().endswith(_PROSE_FILES):
        return chunk_text(section.text, sizes.code, sizes.code_overlap, by_line=True)
    return chunk_text(section.text, sizes.prose, sizes.prose_overlap)


def _search_aid(section: Section, text: str, is_repository: bool) -> str:
    """Extra words that make a chunk easier to find. They are never shown or cited."""
    # A line break can cut a word in two: "com-\npile" becomes "compile".
    words = [a + b for a, b in re.findall(r"(\w+)[-‐\u00ad]\n(\w+)", text)]
    # "verifyPayment" is one word to the index, so add "verify Payment".
    names = set(re.findall(r"\b\w*[a-z0-9][A-Z]\w*\b", text))
    if is_repository:  # file paths say a lot about what is in them
        words.append(section.name)
        names.add(section.name)
    words += sorted(
        re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name) for name in names
    )
    return " ".join(words)
