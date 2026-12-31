"""Measure how well search finds the right passage. Free and offline: no AI is involved.

python -m evaluations.run_retrieval
"""

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from database.database import connect, create_workspace
from evaluations.dataset import Case, load_cases, load_corpus
from evaluations.reports import save_report
from ingestion.document import Document
from retrieval.indexer import ChunkSizes, index_document
from retrieval.search import search

DEPTH = 10
# Each setting is scaled the same way for prose and code.
SIZES = {
    "small (125/60)": ChunkSizes(125, 20, 60, 10),
    "medium (250/125)": ChunkSizes(250, 40, 125, 20),
    "default (500/250)": ChunkSizes(),
    "large (1000/500)": ChunkSizes(1000, 160, 500, 80),
}


def ranks(connection, workspace_id: int, case: Case, corpus: Document) -> list[int | None]:
    """For each gold passage, the position of the first result that shows it, or None."""
    hits = search(connection, workspace_id, case.question, DEPTH).hits
    texts = {section.name: section.text for section in corpus.sections}
    found = []
    for gold in case.evidence:
        first = texts[gold.section][: texts[gold.section].index(gold.contains)].count("\n") + 1
        last = first + gold.contains.count("\n")
        found.append(
            next(
                (
                    position
                    for position, hit in enumerate(hits, start=1)
                    if hit.section == gold.section
                    and hit.start_line <= first
                    and hit.end_line >= last
                ),
                None,
            )
        )
    return found


def summarize(all_ranks: list[int | None]) -> dict:
    total = len(all_ranks)
    recall = {
        f"Recall@{k}": round(sum(r is not None and r <= k for r in all_ranks) / total, 3)
        for k in (1, 3, 5, 10)
    }
    return {**recall, "MRR": round(sum(1 / r for r in all_ranks if r) / total, 3)}


def main() -> None:
    corpus = load_corpus()
    cases = [case for case in load_cases() if case.evidence]
    summary, details = [], []
    with tempfile.TemporaryDirectory() as folder, connect(Path(folder) / "eval.db") as connection:
        for name, sizes in SIZES.items():
            workspace = create_workspace(connection, name)
            index_document(connection, workspace.id, corpus, sizes)
            chunks = connection.execute(
                "SELECT count(*) FROM chunks JOIN sections ON sections.id = section_id"
                " JOIN sources ON sources.id = source_id WHERE workspace_id = ?",
                (workspace.id,),
            ).fetchone()[0]
            found_by_case = [ranks(connection, workspace.id, case, corpus) for case in cases]
            every_rank = [rank for found in found_by_case for rank in found]
            summary.append(
                {"Chunk size (prose/code)": name, "Chunks": chunks, **summarize(every_rank)}
            )
            for case, found in zip(cases, found_by_case, strict=True):
                missed = [
                    gold.section
                    for gold, rank in zip(case.evidence, found, strict=True)
                    if rank is None or rank > 5
                ]
                details.append(
                    {
                        "config": name,
                        "id": case.id,
                        "category": case.category,
                        "question": case.question,
                        "passed": not missed,
                        "problem": f"not in the top 5: {', '.join(missed)}" if missed else "",
                    }
                )
            print(summary[-1])

    path = save_report(
        "retrieval",
        {
            "title": "Search quality",
            "created_at": datetime.now(UTC).date().isoformat(),
            "about": (
                f"{len(cases)} questions about the invented QuickBite project "
                f"({len(corpus.sections)} files). The question is searched as typed, without help "
                "from the Planner. Recall@5 is the share of answer passages among the first 5 "
                "results."
            ),
            "summary": summary,
            "cases": details,
        },
    )
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
