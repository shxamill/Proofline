"""Read a PDF, split it into chunks and store everything needed to search and cite it."""

import re
import sqlite3
from pathlib import PurePath

from database.database import Source, get_source
from ingestion.chunker import chunk_text
from ingestion.pdf_reader import read_pdf


class DuplicateSourceError(ValueError):
    """This exact file is already in the workspace."""


def index_pdf(
    connection: sqlite3.Connection, workspace_id: int, filename: str, data: bytes
) -> Source:
    """Add a PDF to a workspace. Either all of it is stored or none of it."""
    document = read_pdf(data)
    try:
        with connection:  # one transaction
            source_id = connection.execute(
                "INSERT INTO sources (workspace_id, name, content_hash) VALUES (?, ?, ?)",
                (workspace_id, _display_name(filename), document.content_hash),
            ).lastrowid
            for page in document.pages:
                connection.execute(
                    "INSERT INTO pages (source_id, page_number, text) VALUES (?, ?, ?)",
                    (source_id, page.number, page.text),
                )
                connection.executemany(
                    "INSERT INTO chunks"
                    " (source_id, page_number, start_line, end_line, text, split_words)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (
                            source_id,
                            page.number,
                            chunk.start_line,
                            chunk.end_line,
                            chunk.text,
                            _rejoin_split_words(chunk.text),
                        )
                        for chunk in chunk_text(page.text)
                    ],
                )
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
            raise DuplicateSourceError("This exact file is already in the workspace.") from error
        raise
    return get_source(connection, workspace_id, source_id)


def _rejoin_split_words(text: str) -> str:
    """Return the words that a line break cut in two, for example "com-\\npile" as "compile"."""
    return " ".join(a + b for a, b in re.findall(r"(\w+)[-‐\u00ad]\n(\w+)", text))


def _display_name(filename: str) -> str:
    """The name is only ever shown, never opened, but keep it to one tidy line."""
    name = PurePath(filename.replace("\\", "/")).name
    return re.sub(r"[\x00-\x1f\x7f]", "", name)[:200] or "untitled.pdf"
