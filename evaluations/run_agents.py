"""Compare the model alone, the model with search, and the complete Proofline.

    python -m evaluations.run_agents              16 questions, very roughly 150 model calls
    python -m evaluations.run_agents --all        all questions, very roughly 500 model calls

This uses your model quota. Results are saved after every question, so if the quota runs out,
run the same command again later and it continues where it stopped.
"""

import argparse
import asyncio
import os
import re
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from agents.casebook import Casebook, LimitReached, Limits
from agents.orchestrator import run_investigation
from agents.researcher import Quote, write_findings
from agents.runtime import (
    UNUSABLE_ANSWER,
    AgentError,
    default_model,
    missing_key_message,
    model_name,
    run_agent,
)
from database.database import connect, create_workspace
from database.investigations import create_investigation, load_report
from evaluations.dataset import Case, load_cases, load_corpus
from evaluations.metrics import CONFIG_NAMES, score, summarize
from evaluations.reports import FOLDER, load_report_file, save_report
from retrieval.indexer import index_document
from verification.claim_checker import check_quote

BASIC_INSTRUCTION = """
Answer the question about the software project QuickBite. State each fact as a separate claim.
If you do not know the answer, return no claims.
"""


class BasicAnswer(BaseModel):
    claims: list[str] = Field(description="The answer, one fact per claim. Empty if unknown.")


async def answer_basic(case: Casebook, model) -> list[dict]:
    """Version A. The model gets the question and nothing else."""
    prompt = f"Question: {case.question}"
    answer = await run_agent(case, "Basic", BASIC_INSTRUCTION, prompt, model, output=BasicAnswer)
    return [{"text": text, "citations": []} for text in answer.claims]


async def answer_rag(case: Casebook, model) -> list[dict]:
    """Version B. One search, then one answer. Whatever the model says is accepted."""
    case.search(case.question, found_by="Search", limit=8)
    findings = await write_findings(case, model, [], [])
    return [
        {"text": finding.claim, "citations": [_checked(case, q) for q in finding.citations]}
        for finding in findings.claims
    ]


def _checked(case: Casebook, quote: Quote) -> dict:
    """Only for scoring. Version B itself never learns that a quote was wrong."""
    found, _ = check_quote(case, quote)
    section = found.evidence.section if found else ""
    return {"valid": found is not None, "section": section, "quote": quote.quote}


def answer_full(connection, workspace_id: int, investigation_id: int, model) -> list[dict]:
    """Version C. The complete workflow, exactly as the application runs it."""
    run_investigation(investigation_id, model)
    report = load_report(connection, workspace_id, investigation_id)
    if report["status"] == "failed":
        raise AgentError(report["note"])
    if report["verdict"] == "not_found":
        return []
    claims = []
    for claim in report["claims"]:
        if claim["status"] == "rejected":
            continue
        # The report shows the contradicting quote to the user, so it is part of the answer.
        against = [c["quote"] for c in claim["citations"] if c["role"] == "conflicts"]
        claims.append(
            {
                "text": " ".join([claim["text"], *(f"But: {quote}" for quote in against)]),
                "citations": [
                    {"valid": True, "section": c["section"], "quote": c["quote"]}
                    for c in claim["citations"]
                ],
            }
        )
    return claims


def evaluate(connection, workspace_id: int, config: str, case: Case, model) -> dict:
    """Run one version on one question and score the answer."""
    investigation_id = create_investigation(connection, workspace_id, case.question)
    started = time.monotonic()
    broken = ""
    try:
        if config == "full":
            claims = answer_full(connection, workspace_id, investigation_id, model)
        else:
            casebook = Casebook(connection, workspace_id, investigation_id, case.question)
            answer = {"basic": answer_basic, "rag": answer_rag}[config]
            claims = asyncio.run(answer(casebook, model))
    except AgentError as error:
        if UNUSABLE_ANSWER not in str(error):
            raise  # no quota or no connection, so stop and continue another time
        claims, broken = [], str(error)
    seconds = time.monotonic() - started

    events = load_report(connection, workspace_id, investigation_id)["events"]
    tools = [event for event in events if event["action"].startswith("Used ")]
    calls = [event for event in events if event["action"] == "Asked the model"]
    return {
        "config": config,
        "id": case.id,
        "category": case.category,
        "question": case.question,
        "expect": case.expect,
        **score(case, claims),
        # No usable answer is a failure, even when declining would have been right.
        **({"passed": False, "abstained": False, "problem": broken} if broken else {}),
        "tools_total": len(tools),
        "tools_ok": sum(event["ok"] for event in tools),
        "seconds": round(seconds, 2),
        "model_calls": len(calls),
        "tokens": sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in calls),
        "answer": claims,
    }


def choose(cases: list[Case], per_category: int) -> list[Case]:
    """Take the first few of every category, so a small run still covers every kind."""
    counts: dict[str, int] = {}
    chosen = []
    for case in cases:
        counts[case.category] = counts.get(case.category, 0) + 1
        if counts[case.category] <= per_category:
            chosen.append(case)
    return chosen


def run(cases: list[Case], configs: list[str], model, name: str, pause: float = 0) -> dict:
    """Evaluate everything that the saved report does not contain yet."""
    report = load_report_file(name) or {"cases": []}
    done = {(result["config"], result["id"]) for result in report["cases"]}
    todo = [(config, case) for case in cases for config in configs if (config, case.id) not in done]
    with tempfile.TemporaryDirectory() as folder:
        previous = os.environ.get("PROOFLINE_DB")
        os.environ["PROOFLINE_DB"] = str(Path(folder) / "evaluation.db")
        try:
            with connect() as connection:
                workspace = create_workspace(connection, "Evaluation")
                index_document(connection, workspace.id, load_corpus())
                for number, (config, case) in enumerate(todo, start=1):
                    result = evaluate(connection, workspace.id, config, case, model)
                    report["cases"].append(result)
                    _save(name, report)
                    mark = "pass" if result["passed"] else f"FAIL: {result['problem']}"
                    print(f"[{number}/{len(todo)}] {config:5} {case.id}: {mark}")
                    time.sleep(pause)
        finally:
            if previous is None:
                del os.environ["PROOFLINE_DB"]
            else:
                os.environ["PROOFLINE_DB"] = previous
    return report


def _save(name: str, report: dict) -> None:
    limits = Limits.from_settings()
    report |= {
        "title": f"Agent comparison with {model_name()}",
        "created_at": datetime.now(UTC).date().isoformat(),
        "about": (
            "Scored by looking for expected words. Read the answers before trusting it. Limits: "
            f"{limits.seconds:.0f} seconds per question, {limits.reply_tokens} tokens per reply."
        ),
        "summary": summarize(report["cases"]),
    }
    save_report(name, report)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--all", action="store_true", help="use every question")
    parser.add_argument(
        "--configs", nargs="+", choices=list(CONFIG_NAMES), default=list(CONFIG_NAMES)
    )
    parser.add_argument(
        "--pause", type=float, default=5, help="seconds to wait between questions (default 5)"
    )
    options = parser.parse_args()
    load_dotenv()
    if message := missing_key_message():
        print(message)
        return 1

    cases = load_cases()
    if not options.all:
        cases = choose(cases, per_category=2)
    name = "agents-" + re.sub(r"[^\w.-]+", "-", model_name())
    try:
        report = run(cases, options.configs, default_model(), name, options.pause)
    except (AgentError, LimitReached) as error:
        print(f"\nStopped: {error}\nRun the same command again to continue.")
        return 1
    for row in report["summary"]:
        print("\n" + "\n".join(f"{key}: {value}" for key, value in row.items()))
    print(f"\nSaved {FOLDER / name}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
