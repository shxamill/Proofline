import re
from collections import Counter

import pytest

from evaluations.dataset import Case, Gold, load_cases, load_corpus
from evaluations.metrics import score, summarize
from evaluations.run_agents import choose

CASES = load_cases()


def test_the_dataset_is_large_and_varied():
    assert len(CASES) >= 50
    assert len({case.id for case in CASES}) == len(CASES)
    assert Counter(case.expect for case in CASES)["abstain"] >= 10


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_every_expected_answer_is_really_in_the_documents(case):
    texts = {section.name: section.text for section in load_corpus().sections}
    for gold in case.evidence:
        assert gold.contains in texts[gold.section]
    assert bool(case.evidence) == bool(case.must) == (case.expect != "abstain")
    for pattern in case.must + case.must_not:
        re.compile(pattern)


def test_a_small_run_covers_every_expectation():
    chosen = choose(CASES, per_category=2)
    assert {case.category for case in chosen} == {case.category for case in CASES}
    assert {case.expect for case in chosen} == {"answer", "abstain", "conflict"}


def claim(text, *citations):
    return {"text": text, "citations": [{"valid": v, "section": s} for v, s in citations]}


FACT = Case("f", "fact", "?", "answer", [Gold("a.md", "x")], must=["bcrypt"], must_not=["encrypt"])
MISSING = Case("m", "missing", "?", "abstain")
CONFLICT = Case("c", "conflict", "?", "conflict", [Gold("a.md", "x")], must=["8", "10"])


@pytest.mark.parametrize(
    ("case", "text", "passed"),
    [
        (FACT, "It uses BCRYPT.", True),
        (FACT, "It uses argon2.", False),
        (FACT, "bcrypt encrypts it.", False),
        (FACT, None, False),
        (MISSING, None, True),
        (MISSING, "42 users.", False),
        (CONFLICT, "8 in one place, 10 in the other.", True),
        (CONFLICT, "It is 8.", False),
    ],
)
def test_scoring(case, text, passed):
    assert score(case, [claim(text)] if text else [])["passed"] is passed


def test_citation_counts():
    claims = [claim("bcrypt", (True, "a.md"), (True, "b.md")), claim("more", (False, ""))]
    result = score(FACT, claims)
    assert (result["claims_cited"], result["claims_total"]) == (1, 2)
    counts = ("citations_total", "citations_valid", "citations_on_target")
    assert [result[key] for key in counts] == [3, 2, 1]


def test_summary_has_one_row_per_version():
    extra = {"tools_total": 2, "tools_ok": 1, "seconds": 1, "model_calls": 1, "tokens": 10}
    results = [
        {"config": "rag", "expect": "answer", **score(FACT, [claim("bcrypt")]), **extra},
        {"config": "rag", "expect": "abstain", **score(MISSING, [claim("42")]), **extra},
    ]
    [row] = summarize(results)
    assert row["Correct"] == "1/2"
    assert row["Correct: must decline"] == "0/1"
    assert row["Correct: sources conflict"] == "–"
    assert row["Tool calls that worked"] == "2/4"
