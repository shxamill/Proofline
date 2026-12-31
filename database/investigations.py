"""Store and load investigations: evidence, claims, citations and the event timeline."""

import json
import sqlite3
from dataclasses import dataclass, field

from database.database import get_source, source_link

# What the interface shows for a finished investigation, and for each claim in it.
SUPPORTED = "supported"
PARTIALLY_SUPPORTED = "partially_supported"
CONFLICTING = "conflicting"
NOT_FOUND = "not_found"  # investigations only
REJECTED = "rejected"  # claims only: never part of the answer


@dataclass(frozen=True)
class Evidence:
    id: int
    number: int
    source_id: int
    source_name: str
    version: str
    section: str
    start_line: int
    end_line: int
    text: str

    @property
    def label(self) -> str:
        return f"E{self.number}"

    @property
    def location(self) -> str:
        return f"{self.section}, lines {self.start_line}-{self.end_line}"


@dataclass(frozen=True)
class CheckedQuote:
    """A quote that Python has already found in the stored source."""

    evidence: Evidence
    quote: str
    start_line: int
    end_line: int


@dataclass
class Claim:
    text: str
    status: str
    reason: str
    supports: list[CheckedQuote] = field(default_factory=list)
    conflicts: list[CheckedQuote] = field(default_factory=list)


def create_investigation(connection: sqlite3.Connection, workspace_id: int, question: str) -> int:
    with connection:
        return connection.execute(
            "INSERT INTO investigations (workspace_id, question, status) VALUES (?, ?, 'queued')",
            (workspace_id, question),
        ).lastrowid


def set_status(connection: sqlite3.Connection, investigation_id: int, status: str, note: str = ""):
    with connection:
        connection.execute(
            "UPDATE investigations SET status = ?, note = ? WHERE id = ?",
            (status, note, investigation_id),
        )


def fail_unfinished(connection: sqlite3.Connection) -> None:
    """After a restart nothing is running any more, whatever the database says."""
    with connection:
        connection.execute(
            "UPDATE investigations SET status = 'failed',"
            " note = 'Proofline was closed before this finished.'"
            " WHERE status IN ('queued', 'running')"
        )


def add_evidence(
    connection: sqlite3.Connection,
    investigation_id: int,
    source_id: int,
    section: str,
    start_line: int,
    end_line: int,
    found_by: str,
) -> Evidence:
    """Record a passage and give it the next number. Only this function creates evidence ids."""
    with connection:
        evidence_id = connection.execute(
            """
            INSERT INTO evidence
                (investigation_id, number, section_id, start_line, end_line, found_by)
            SELECT ?, (SELECT coalesce(max(number), 0) + 1 FROM evidence
                       WHERE investigation_id = ?),
                   id, ?, ?, ? FROM sections WHERE source_id = ? AND name = ?
            """,
            (
                investigation_id,
                investigation_id,
                start_line,
                end_line,
                found_by,
                source_id,
                section,
            ),
        ).lastrowid
    [evidence] = _load_evidence(connection, "evidence.id = ?", evidence_id)
    return evidence


def list_evidence(connection: sqlite3.Connection, investigation_id: int) -> list[Evidence]:
    return _load_evidence(connection, "evidence.investigation_id = ?", investigation_id)


def _load_evidence(connection: sqlite3.Connection, condition: str, value: int) -> list[Evidence]:
    rows = connection.execute(
        f"""
        SELECT evidence.id, evidence.number, evidence.start_line, evidence.end_line,
               sections.name AS section, sections.text, sources.id AS source_id,
               sources.name AS source_name, sources.version
        FROM evidence
        JOIN sections ON sections.id = evidence.section_id
        JOIN sources ON sources.id = sections.source_id
        WHERE {condition}
        ORDER BY evidence.number
        """,  # noqa: S608 - the condition is one of two constants above
        (value,),
    )
    # The passage is cut from the source each time, so it cannot drift away from it.
    return [
        Evidence(
            **{**row, "text": lines_of(row["text"], row["start_line"], row["end_line"])},
        )
        for row in rows
    ]


def lines_of(text: str, start_line: int, end_line: int) -> str:
    return "\n".join(text.split("\n")[max(start_line, 1) - 1 : end_line])


def add_event(
    connection: sqlite3.Connection,
    investigation_id: int,
    agent: str,
    action: str,
    detail: str = "",
    ok: bool = True,
    duration_ms: int = 0,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> None:
    with connection:
        connection.execute(
            "INSERT INTO events (investigation_id, agent, action, detail, ok, duration_ms,"
            " input_tokens, output_tokens) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                investigation_id,
                agent,
                action,
                detail[:500],
                ok,
                duration_ms,
                input_tokens,
                output_tokens,
            ),
        )


def finish_investigation(
    connection: sqlite3.Connection,
    investigation_id: int,
    verdict: str,
    claims: list[Claim],
    missing: list[str],
    note: str,
) -> None:
    """Save the whole result at once, so nobody ever sees half a report."""
    with connection:
        for claim in claims:
            claim_id = connection.execute(
                "INSERT INTO claims (investigation_id, text, status, reason) VALUES (?, ?, ?, ?)",
                (investigation_id, claim.text, claim.status, claim.reason),
            ).lastrowid
            for role, quotes in (("supports", claim.supports), ("conflicts", claim.conflicts)):
                connection.executemany(
                    "INSERT INTO citations"
                    " (claim_id, evidence_id, role, quote, start_line, end_line)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (claim_id, q.evidence.id, role, q.quote, q.start_line, q.end_line)
                        for q in quotes
                    ],
                )
        connection.execute(
            "UPDATE investigations SET status = 'completed', verdict = ?, missing = ?, note = ?"
            " WHERE id = ?",
            (verdict, json.dumps(missing), note, investigation_id),
        )


def list_investigations(connection: sqlite3.Connection, workspace_id: int) -> list[dict]:
    rows = connection.execute(
        "SELECT id, question, status, verdict, created_at FROM investigations"
        " WHERE workspace_id = ? ORDER BY id DESC",
        (workspace_id,),
    )
    return [dict(row) for row in rows]


def delete_investigation(
    connection: sqlite3.Connection, workspace_id: int, investigation_id: int
) -> None:
    with connection:
        connection.execute(
            "DELETE FROM investigations WHERE id = ? AND workspace_id = ?",
            (investigation_id, workspace_id),
        )


def load_report(
    connection: sqlite3.Connection, workspace_id: int, investigation_id: int
) -> dict | None:
    """Everything needed to show an investigation, finished or not."""
    row = connection.execute(
        "SELECT * FROM investigations WHERE id = ? AND workspace_id = ?",
        (investigation_id, workspace_id),
    ).fetchone()
    if row is None:
        return None

    evidence = {item.id: item for item in list_evidence(connection, investigation_id)}
    claims = []
    for claim in connection.execute(
        "SELECT * FROM claims WHERE investigation_id = ? ORDER BY id", (investigation_id,)
    ):
        citations = []
        for citation in connection.execute(
            "SELECT * FROM citations WHERE claim_id = ? ORDER BY rowid", (claim["id"],)
        ):
            item = evidence[citation["evidence_id"]]
            source = get_source(connection, workspace_id, item.source_id)
            start, end = citation["start_line"], citation["end_line"]
            citations.append(
                {
                    "evidence": item.label,
                    "role": citation["role"],
                    "quote": citation["quote"],
                    "source": item.source_name,
                    "source_id": item.source_id,
                    "version": item.version,
                    "section": item.section,
                    "start_line": start,
                    "end_line": end,
                    "link": source_link(source, item.section, start, end),
                    "passage": item.text,
                }
            )
        claims.append(
            {
                "text": claim["text"],
                "status": claim["status"],
                "reason": claim["reason"],
                "citations": citations,
            }
        )
    events = connection.execute(
        "SELECT at, agent, action, detail, ok, duration_ms, input_tokens, output_tokens"
        " FROM events WHERE investigation_id = ? ORDER BY id",
        (investigation_id,),
    )
    return {
        "id": row["id"],
        "question": row["question"],
        "status": row["status"],
        "verdict": row["verdict"],
        "missing": json.loads(row["missing"]),
        "note": row["note"],
        "created_at": row["created_at"],
        "claims": claims,
        "events": [{**event, "ok": bool(event["ok"])} for event in events],
    }
