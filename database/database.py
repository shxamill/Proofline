"""SQLite storage for workspaces, sources, pages and chunks."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path("data/proofline.db")

# AUTOINCREMENT means a deleted source's id is never handed to a new source.
# Without it, an old citation could silently start pointing at a different document.
#
# `pages` holds the full text and is what citations are checked against.
# `chunks` holds the smaller pieces that search returns. Its `split_words` column lists
# words the layout broke in two ("com-" / "pile"), rejoined so that search can find
# them. It is a search aid only: `text` stays exactly as it is on the page.
# `chunks_fts` is the search index. It stores no text of its own ("external
# content"), so the triggers keep it in step with `chunks`.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS sources (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    uploaded_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (workspace_id, content_hash)
);

CREATE TABLE IF NOT EXISTS pages (
    source_id   INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    text        TEXT NOT NULL,
    PRIMARY KEY (source_id, page_number)
);

CREATE TABLE IF NOT EXISTS chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id   INTEGER NOT NULL,
    page_number INTEGER NOT NULL,
    start_line  INTEGER NOT NULL,
    end_line    INTEGER NOT NULL,
    text        TEXT NOT NULL,
    split_words TEXT NOT NULL,
    FOREIGN KEY (source_id, page_number)
        REFERENCES pages(source_id, page_number) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS chunks_by_page ON chunks(source_id, page_number);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, split_words, content='chunks', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_after_insert AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text, split_words)
    VALUES (new.id, new.text, new.split_words);
END;
CREATE TRIGGER IF NOT EXISTS chunks_after_delete AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text, split_words)
    VALUES ('delete', old.id, old.text, old.split_words);
END;
"""


@dataclass(frozen=True)
class Workspace:
    id: int
    name: str


@dataclass(frozen=True)
class Source:
    id: int
    workspace_id: int
    name: str
    content_hash: str
    uploaded_at: str


@contextmanager
def connect(path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open the database, creating it if needed, and always close it again."""
    path = path or os.environ.get("PROOFLINE_DB") or DEFAULT_PATH
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")  # SQLite leaves this off by default
        connection.execute("PRAGMA secure_delete = ON")  # overwrite deleted text with zeros
        connection.executescript(_SCHEMA)
        with connection:
            connection.execute(
                "INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('secure-delete', 1)"
            )
        yield connection
    finally:
        connection.close()


def create_workspace(connection: sqlite3.Connection, name: str) -> Workspace:
    name = name.strip()
    if not name:
        raise ValueError("A workspace needs a name.")
    try:
        with connection:
            cursor = connection.execute("INSERT INTO workspaces (name) VALUES (?)", (name,))
    except sqlite3.IntegrityError as error:
        raise ValueError(f"A workspace named “{name}” already exists.") from error
    return Workspace(cursor.lastrowid, name)


def list_workspaces(connection: sqlite3.Connection) -> list[Workspace]:
    rows = connection.execute("SELECT id, name FROM workspaces ORDER BY name")
    return [Workspace(**row) for row in rows]


def delete_workspace(connection: sqlite3.Connection, workspace_id: int) -> None:
    """Delete a workspace and, through the foreign keys, everything inside it."""
    with connection:
        connection.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))


def list_sources(connection: sqlite3.Connection, workspace_id: int) -> list[Source]:
    rows = connection.execute(
        "SELECT * FROM sources WHERE workspace_id = ? ORDER BY id", (workspace_id,)
    )
    return [Source(**row) for row in rows]


def get_source(connection: sqlite3.Connection, workspace_id: int, source_id: int) -> Source | None:
    row = connection.execute(
        "SELECT * FROM sources WHERE id = ? AND workspace_id = ?", (source_id, workspace_id)
    ).fetchone()
    return Source(**row) if row else None


def delete_source(connection: sqlite3.Connection, workspace_id: int, source_id: int) -> None:
    with connection:
        connection.execute(
            "DELETE FROM sources WHERE id = ? AND workspace_id = ?", (source_id, workspace_id)
        )


def get_pages(connection: sqlite3.Connection, source_id: int) -> dict[int, str]:
    """Return the text of every page, keyed by page number."""
    rows = connection.execute(
        "SELECT page_number, text FROM pages WHERE source_id = ? ORDER BY page_number",
        (source_id,),
    )
    return {row["page_number"]: row["text"] for row in rows}
