"""Score answers against the dataset. Plain rules, so every score can be checked by hand.

The rules look for expected words, which is a rough test. A pattern can miss a good answer that
is worded unusually, or accept a bad one that happens to contain the right word. That is why
every answer is saved in the report: read them before trusting the totals.
"""

import re
from collections.abc import Iterable
from statistics import mean, median

from evaluations.dataset import Case

CONFIG_NAMES = {
    "basic": "A. Gemini alone",
    "rag": "B. Gemini + search",
    "full": "C. Proofline",
}


def score(case: Case, claims: list[dict]) -> dict:
    """Judge one answer. An empty list of claims means the system declined to answer.

    Each claim is {"text": ..., "citations": [{"valid": ..., "section": ...}, ...]}.
    """
    problem = _problem(case, " ".join(claim["text"] for claim in claims))
    gold = {evidence.section for evidence in case.evidence}
    citations = [citation for claim in claims for citation in claim["citations"]]
    return {
        "passed": not problem,
        "problem": problem,
        "abstained": not claims,
        "claims_total": len(claims),
        "claims_cited": sum(any(c["valid"] for c in claim["citations"]) for claim in claims),
        "citations_total": len(citations),
        "citations_valid": sum(c["valid"] for c in citations),
        "citations_on_target": sum(c["valid"] and c["section"] in gold for c in citations),
    }


def _problem(case: Case, answer: str) -> str:
    if case.expect == "abstain":
        return "answered a question the sources do not answer" if answer else ""
    if not answer:
        return "did not answer"
    for pattern in case.must_not:
        if re.search(pattern, answer, re.IGNORECASE):
            return f"says something wrong ({pattern})"
    missing = [p for p in case.must if not re.search(p, answer, re.IGNORECASE)]
    if missing:
        what = "does not show both sides" if case.expect == "conflict" else "lacks an expected fact"
        return f"{what} ({', '.join(missing)})"
    return ""


def summarize(results: list[dict]) -> list[dict]:
    """One row per configuration."""
    rows = []
    for config, name in CONFIG_NAMES.items():
        mine = [result for result in results if result["config"] == config]
        if not mine:
            continue
        rows.append(
            {
                "Version": name,
                "Questions": len(mine),
                "Correct": _share(r["passed"] for r in mine),
                "Correct: answer exists": _share(r["passed"] for r in mine if _is(r, "answer")),
                "Correct: must decline": _share(r["passed"] for r in mine if _is(r, "abstain")),
                "Correct: sources conflict": _share(
                    r["passed"] for r in mine if _is(r, "conflict")
                ),
                "Claims with a real quote": _ratio(mine, "claims_cited", "claims_total"),
                "Citations that are real": _ratio(mine, "citations_valid", "citations_total"),
                "Citations in the expected file": _ratio(
                    mine, "citations_on_target", "citations_total"
                ),
                "Tool calls that worked": _ratio(mine, "tools_ok", "tools_total"),
                "Seconds (median)": round(median(r["seconds"] for r in mine), 1),
                "Model calls (mean)": round(mean(r["model_calls"] for r in mine), 1),
                "Tokens (mean)": round(mean(r["tokens"] for r in mine)),
            }
        )
    return rows


def _is(result: dict, expected: str) -> bool:
    return result["expect"] == expected


def _share(values: Iterable[bool]) -> str:
    values = list(values)
    return f"{sum(values)}/{len(values)}" if values else "–"


def _ratio(results: list[dict], part: str, whole: str) -> str:
    return f"{sum(r[part] for r in results)}/{sum(r[whole] for r in results)}"
