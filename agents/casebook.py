"""Everything one investigation has collected, and the limits it must stay within."""

import os
import secrets
import sqlite3
import time
from dataclasses import dataclass

from database.database import get_section_text, list_sources
from database.investigations import Evidence, add_event, add_evidence, lines_of
from retrieval.search import search


@dataclass(frozen=True)
class Limits:
    """An agent could otherwise keep researching, and spending quota, forever."""

    rounds: int = 2
    model_calls: int = 18
    research_turns: int = 5  # model calls per round for the Researcher
    evidence_chars: int = 60_000  # roughly 15,000 tokens
    passage_chars: int = 6_000
    claims: int = 8  # per round
    reply_tokens: int = 16_000  # per model call, including its hidden thinking
    seconds: float = 300

    @classmethod
    def from_settings(cls) -> "Limits":
        """The defaults, unless .env changes them. A model on your own computer may need this."""
        return cls(
            seconds=float(os.environ.get("PROOFLINE_MAX_SECONDS") or cls.seconds),
            reply_tokens=int(os.environ.get("PROOFLINE_MAX_REPLY_TOKENS") or cls.reply_tokens),
        )


class LimitReached(Exception):
    """A limit stopped the investigation. What was verified so far is still valid."""


class Casebook:
    def __init__(
        self,
        connection: sqlite3.Connection,
        workspace_id: int,
        investigation_id: int,
        question: str,
        limits: Limits | None = None,
    ):
        self.connection = connection
        self.workspace_id = workspace_id
        self.investigation_id = investigation_id
        self.question = question
        self.limits = limits or Limits.from_settings()
        self.evidence: dict[str, Evidence] = {}
        self.model_calls = 0
        self._deadline = time.monotonic() + self.limits.seconds
        # Marks where untrusted text begins and ends. A document cannot fake the
        # closing tag because it cannot know this value.
        self._boundary = f"passage-{secrets.token_hex(4)}"

    def log(self, agent: str, action: str, detail: str = "", ok: bool = True, **usage) -> None:
        add_event(self.connection, self.investigation_id, agent, action, detail, ok, **usage)

    def count_model_call(self) -> None:
        if self.model_calls >= self.limits.model_calls:
            raise LimitReached(f"the limit of {self.limits.model_calls} model calls was reached")
        if time.monotonic() > self._deadline:
            raise LimitReached(f"the limit of {self.limits.seconds:.0f} seconds was reached")
        self.model_calls += 1

    @property
    def evidence_is_full(self) -> bool:
        return sum(len(e.text) for e in self.evidence.values()) >= self.limits.evidence_chars

    def search(self, query: str, found_by: str, limit: int = 5) -> list[Evidence]:
        hits = search(self.connection, self.workspace_id, query, limit).hits
        return [
            self.collect(hit.source_id, hit.section, hit.start_line, hit.end_line, found_by)
            for hit in hits
        ]

    def collect(
        self, source_id: int, section: str, start_line: int, end_line: int, found_by: str
    ) -> Evidence:
        """Record a passage as evidence, or return the evidence that already covers it."""
        for known in self.evidence.values():
            if (
                (known.source_id, known.section) == (source_id, section)
                and known.start_line <= start_line
                and known.end_line >= end_line
            ):
                return known
        evidence = add_evidence(
            self.connection,
            self.investigation_id,
            source_id,
            section,
            start_line,
            end_line,
            found_by,
        )
        self.evidence[evidence.label] = evidence
        return evidence

    def nearby_text(self, evidence: Evidence, start_line: int, end_line: int) -> str:
        """The lines around a quote, so it cannot be judged out of context."""
        text = get_section_text(self.connection, evidence.source_id, evidence.section) or ""
        return lines_of(text, start_line - 8, end_line + 8)[: self.limits.passage_chars]

    def show(self, label: str, source: str, location: str, text: str) -> str:
        """Wrap untrusted text for a prompt."""
        header = f'id="{label}" source="{_attribute(source)}" location="{_attribute(location)}"'
        return f"<{self._boundary} {header}>\n{text}\n</{self._boundary}>"

    def show_evidence(self, items: list[Evidence]) -> str:
        limit = self.limits.passage_chars
        return "\n\n".join(
            self.show(e.label, e.source_name, e.location, e.text[:limit]) for e in items
        )

    def show_sources(self) -> str:
        """List the sources by name so that agents know what there is to look at."""
        lines = []
        for source in list_sources(self.connection, self.workspace_id):
            lines.append(f"source_id {source.id}: {source.name} ({source.kind})")
            if source.warning:
                lines.append(f"  Not everything could be read: {source.warning}")
        return self.show("sources", "Proofline", "list of sources", "\n".join(lines))


def _attribute(text: str) -> str:
    return text.replace('"', "'").replace("<", "(").replace(">", ")").replace("\n", " ")
