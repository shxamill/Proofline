"""The only things the Researcher can do. All of them just read stored sources.

There is no tool that writes, runs code or opens a web address, so a malicious
document has nothing useful to trick the model into calling.

The descriptions below are sent to the model, so they are written for it.
"""

from agents.casebook import Casebook
from database.database import get_section_text, get_source, list_section_names
from database.investigations import Evidence

MAX_LINES_PER_READ = 150
MAX_NAMES = 200


class ResearchTools:
    def __init__(self, case: Casebook):
        self._case = case
        # The prompt already contains these. Sending a passage twice only costs tokens.
        self._shown = set(case.evidence)

    def all(self) -> list:
        return [self.search_sources, self.read_source, self.list_sections]

    def search_sources(self, query: str) -> dict:
        """Search every source for passages containing the words in the query.

        The search matches words, not meanings, so try several different words that a
        document or programmer might use.

        Args:
            query: A few specific words, for example "bcrypt hash password".
        """
        if self._case.evidence_is_full:
            return _FULL
        found = self._case.search(query, found_by="Researcher")
        if not found:
            return {"passages": [], "note": "No passage contains any of these words."}
        return {"passages": [self._describe(evidence) for evidence in found]}

    def read_source(self, source_id: int, section: str, start_line: int, end_line: int) -> dict:
        """Read lines from one section, for example to see what surrounds a passage.

        Args:
            source_id: The number of the source.
            section: The exact section name, such as "page 5" or "src/auth.js".
            start_line: The first line to read, starting from 1.
            end_line: The last line to read. At most 150 lines are returned.
        """
        if self._case.evidence_is_full:
            return _FULL
        text = self._section_text(source_id, section)
        if text is None:
            return {"error": "There is no such section. Use list_sections to see the names."}
        last_line = text.count("\n") + 1
        start_line = max(1, start_line)
        end_line = min(end_line, last_line, start_line + MAX_LINES_PER_READ - 1)
        if start_line > end_line:
            return {"error": f"This section has lines 1 to {last_line}."}
        evidence = self._case.collect(source_id, section, start_line, end_line, "Researcher")
        return {"passages": [self._describe(evidence)], "last_line_of_section": last_line}

    def list_sections(self, source_id: int, name_contains: str = "") -> dict:
        """List the pages or files of a source.

        Args:
            source_id: The number of the source.
            name_contains: Only list names containing this text, for example "auth".
        """
        if get_source(self._case.connection, self._case.workspace_id, source_id) is None:
            return {"error": "There is no such source."}
        names = [
            name
            for name in list_section_names(self._case.connection, source_id)
            if name_contains.lower() in name.lower()
        ]
        return {"sections": names[:MAX_NAMES], "not_shown": max(0, len(names) - MAX_NAMES)}

    def _section_text(self, source_id: int, section: str) -> str | None:
        # get_source checks the workspace, so other workspaces stay out of reach.
        if get_source(self._case.connection, self._case.workspace_id, source_id) is None:
            return None
        return get_section_text(self._case.connection, source_id, section)

    def _describe(self, evidence: Evidence) -> dict:
        passage = {
            "evidence_id": evidence.label,
            "source_id": evidence.source_id,
            "source": evidence.source_name,
            "section": evidence.section,
            "lines": f"{evidence.start_line}-{evidence.end_line}",
        }
        if evidence.label in self._shown:
            return {**passage, "note": "You already have this passage."}
        self._shown.add(evidence.label)
        return {**passage, "untrusted_text": evidence.text[: self._case.limits.passage_chars]}


_FULL = {"error": "The evidence limit is reached. Stop researching."}
