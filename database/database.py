"""SQLite storage: the schema, and the functions for workspaces and sources."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

DEFAULT_PATH = Path("data/proofline.db")
SCHEMA_VERSION = 2

# AUTOINCREMENT means a deleted source's id is never handed to a new source.
# Without it, an old citation could silently start pointing at a different document.
#
# `sections` holds the full text and is what citations are checked against.
# `chunks` holds the smaller pieces that search returns. Its `search_aid` column holds
# extra words that help search only: words the layout broke in two, and the parts of
# names such as verifyPayment. `text` always stays exactly as it is in the section.
# `chunks_fts` is the search index. It stores no text of its own ("external
# content"), so the triggers keep it in step with `chunks`.
#
# `evidence` and `citations` point at sections, so deleting a source also deletes
# every quotation taken from it.
_SCHEMA = """
BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS workspaces (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS sources (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('pdf', 'github', 'web')),
    name         TEXT NOT NULL,
    origin       TEXT NOT NULL,
    version      TEXT NOT NULL,
    warning      TEXT NOT NULL,
    added_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (workspace_id, version)
);

CREATE TABLE IF NOT EXISTS sections (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    name      TEXT NOT NULL,
    text      TEXT NOT NULL,
    UNIQUE (source_id, name)
);

CREATE TABLE IF NOT EXISTS chunks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
    start_line INTEGER NOT NULL,
    end_line   INTEGER NOT NULL,
    text       TEXT NOT NULL,
    search_aid TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_by_section ON chunks(section_id);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, search_aid, content='chunks', content_rowid='id', tokenize='porter unicode61'
);
INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('secure-delete', 1);
CREATE TRIGGER IF NOT EXISTS chunks_after_insert AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text, search_aid)
    VALUES (new.id, new.text, new.search_aid);
END;
CREATE TRIGGER IF NOT EXISTS chunks_after_delete AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text, search_aid)
    VALUES ('delete', old.id, old.text, old.search_aid);
END;

CREATE TABLE IF NOT EXISTS investigations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    question     TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    verdict      TEXT,
    missing      TEXT NOT NULL DEFAULT '[]',  -- JSON list: what could not be verified
    note         TEXT NOT NULL DEFAULT '',    -- why it failed or stopped early
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS investigations_by_workspace ON investigations(workspace_id);

CREATE TABLE IF NOT EXISTS evidence (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id INTEGER NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
    number           INTEGER NOT NULL,  -- shown as E1, E2, ...
    section_id       INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
    start_line       INTEGER NOT NULL,
    end_line         INTEGER NOT NULL,
    found_by         TEXT NOT NULL,
    UNIQUE (investigation_id, number)
);
CREATE INDEX IF NOT EXISTS evidence_by_section ON evidence(section_id);

CREATE TABLE IF NOT EXISTS claims (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id INTEGER NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
    text             TEXT NOT NULL,
    status           TEXT NOT NULL,
    reason           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS claims_by_investigation ON claims(investigation_id);

CREATE TABLE IF NOT EXISTS citations (
    claim_id    INTEGER NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    evidence_id INTEGER NOT NULL REFERENCES evidence(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('supports', 'conflicts')),
    quote       TEXT NOT NULL,
    start_line  INTEGER NOT NULL,
    end_line    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS citations_by_claim ON citations(claim_id);
CREATE INDEX IF NOT EXISTS citations_by_evidence ON citations(evidence_id);

CREATE TABLE IF NOT EXISTS events (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id INTEGER NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
    at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    agent            TEXT NOT NULL,
    action           TEXT NOT NULL,
    detail           TEXT NOT NULL,
    ok               INTEGER NOT NULL,
    duration_ms      INTEGER NOT NULL,
    input_tokens     INTEGER,
    output_tokens    INTEGER
);
CREATE INDEX IF NOT EXISTS events_by_investigation ON events(investigation_id);
"""


class DatabaseVersionError(RuntimeError):
    pass


@dataclass(frozen=True)
class Workspace:
    id: int
    name: str


@dataclass(frozen=True)
class Source:
    id: int
    workspace_id: int
    kind: str
    name: str
    origin: str
    version: str
    warning: str
    added_at: str


def database_path() -> Path:
    return Path(os.environ.get("PROOFLINE_DB") or DEFAULT_PATH)


@contextmanager
def connect(path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open the database, creating it if needed, and always close it again."""
    path = Path(path or database_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    # FastAPI may open, use and close a connection in different threads, but never at the same
    # time: every request has its own. So the check that forbids this is not needed.
    connection = sqlite3.connect(path, timeout=30, check_same_thread=False)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")  # SQLite leaves this off by default
        connection.execute("PRAGMA secure_delete = ON")  # overwrite deleted text with zeros
        _prepare_schema(connection, path)
        yield connection
    finally:
        connection.close()


def _prepare_schema(connection: sqlite3.Connection, path: Path) -> None:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    if version or connection.execute("SELECT 1 FROM sqlite_master").fetchone():
        # Another process may have created the schema between the two reads above.
        if connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION:
            return
        raise DatabaseVersionError(
            f"{path} was made by a different version of Proofline. Move or delete that file, "
            "then add your sources again."
        )
    connection.executescript(f"{_SCHEMA} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;")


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


def workspace_exists(connection: sqlite3.Connection, workspace_id: int) -> bool:
    row = connection.execute("SELECT 1 FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    return row is not None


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


def list_section_names(connection: sqlite3.Connection, source_id: int) -> list[str]:
    rows = connection.execute(
        "SELECT name FROM sections WHERE source_id = ? ORDER BY id", (source_id,)
    )
    return [row["name"] for row in rows]


def get_section_text(connection: sqlite3.Connection, source_id: int, name: str) -> str | None:
    row = connection.execute(
        "SELECT text FROM sections WHERE source_id = ? AND name = ?", (source_id, name)
    ).fetchone()
    return row["text"] if row else None


def source_link(source: Source, section: str, start_line: int, end_line: int) -> str:
    """Return a web address for a location, or "" if it is not on the web."""
    if source.kind == "github" and source.origin:
        path = f"{source.origin}/blob/{source.version}/{quote(section)}"
        return f"{path}?plain=1#L{start_line}-L{end_line}"
    return source.origin
