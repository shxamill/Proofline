"""Find the chunks most relevant to a question, using SQLite FTS5 and BM25.

BM25 scores a chunk higher when it contains more of the question's words, when
those words are rare in the index, and when the chunk is short. It compares
words, not meanings: "sign-in" will not find "authentication".
"""

import re
import sqlite3
from dataclasses import dataclass

# Words that appear in most questions and say nothing about the topic.
_STOPWORDS = frozenset(
    "a an and any are as at be been but by can could did do does for from had has have how i if in"
    " into is it its me my of on or our should so tell than that the their them then there these"
    " they this those to us was we were what when where which who whom whose why will with would"
    " you your".split()
)


@dataclass(frozen=True)
class SearchHit:
    chunk_id: int
    source_id: int
    source_name: str
    section: str  # "page 5" or "src/auth.js"
    start_line: int
    end_line: int
    text: str
    score: float  # higher is better, only comparable within one search
    matched_terms: tuple[str, ...]


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    terms: tuple[str, ...]  # the words actually searched for
    missing_terms: tuple[str, ...]  # words that appear nowhere in the workspace


def query_terms(question: str) -> tuple[str, ...]:
    """Reduce a question to the distinct words worth searching for."""
    words = list(dict.fromkeys(re.findall(r"\w+", question.lower())))
    return tuple(word for word in words if word not in _STOPWORDS) or tuple(words)


def search(
    connection: sqlite3.Connection, workspace_id: int, question: str, limit: int = 5
) -> SearchResult:
    """Return the best-matching chunks in one workspace, best first."""
    terms = query_terms(question)
    if not terms:
        return SearchResult([], (), ())

    rows = connection.execute(
        """
        SELECT chunks.id AS chunk_id, sources.id AS source_id, sources.name AS source_name,
               sections.name AS section, chunks.start_line, chunks.end_line,
               chunks.text, -bm25(chunks_fts) AS score
        FROM chunks_fts
        JOIN chunks ON chunks.id = chunks_fts.rowid
        JOIN sections ON sections.id = chunks.section_id
        JOIN sources ON sources.id = sections.source_id
        WHERE chunks_fts MATCH ? AND sources.workspace_id = ?
        ORDER BY score DESC, chunks.id
        LIMIT ?
        """,
        (" OR ".join(_quoted(term) for term in terms), workspace_id, limit),
    ).fetchall()

    chunks_by_term = {term: _chunks_containing(connection, workspace_id, term) for term in terms}
    hits = [
        SearchHit(
            **row,
            matched_terms=tuple(t for t in terms if row["chunk_id"] in chunks_by_term[t]),
        )
        for row in rows
    ]
    return SearchResult(hits, terms, tuple(t for t in terms if not chunks_by_term[t]))


def _quoted(term: str) -> str:
    """Quote a word so FTS5 reads it as text, never as an operator such as NOT or NEAR."""
    return f'"{term}"'  # safe because terms come from \w+ and cannot contain a quote


def _chunks_containing(connection: sqlite3.Connection, workspace_id: int, term: str) -> set[int]:
    rows = connection.execute(
        """
        SELECT chunks.id FROM chunks_fts
        JOIN chunks ON chunks.id = chunks_fts.rowid
        JOIN sections ON sections.id = chunks.section_id
        JOIN sources ON sources.id = sections.source_id
        WHERE chunks_fts MATCH ? AND sources.workspace_id = ?
        """,
        (_quoted(term), workspace_id),
    )
    return {row["id"] for row in rows}
