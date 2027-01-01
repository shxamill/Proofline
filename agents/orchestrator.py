"""The controller. Ordinary Python that decides which agent runs next and when to stop.

Plan → collect → write findings → check quotes → verify → (one more round) → report

The report itself is not written by a model. It shows the verified claims word for word,
because a model asked to polish them could add something nobody checked.
"""

import asyncio
import logging

from agents.casebook import Casebook, LimitReached, Limits
from agents.planner import make_plan
from agents.researcher import collect_evidence, write_findings
from agents.runtime import AgentError, default_model
from agents.verifier import review_claims
from database.database import connect
from database.investigations import Claim, finish_investigation, set_status
from verification.claim_checker import (
    apply_review,
    check_findings,
    overall_verdict,
    reports_only_a_gap,
)

_CONTROLLER = "Controller"


class _Progress:
    """What is known so far. Kept outside the steps so that hitting a limit loses nothing."""

    def __init__(self):
        self.accepted: list[Claim] = []
        self.rejected: list[Claim] = []
        self.missing: list[str] = []
        self.coverage = "NOT_ANSWERED"


def run_investigation(investigation_id: int, model=None, limits: Limits | None = None) -> None:
    """Carry out a queued investigation from start to finish and save the result."""
    with connect() as connection:
        row = connection.execute(
            "SELECT workspace_id, question FROM investigations WHERE id = ?", (investigation_id,)
        ).fetchone()
        if row is None:
            return  # deleted while it was waiting
        set_status(connection, investigation_id, "running")
        case = Casebook(connection, row["workspace_id"], investigation_id, row["question"], limits)
        progress = _Progress()
        note = ""
        try:
            try:
                asyncio.run(_investigate(case, model or default_model(), progress))
            except (LimitReached, TimeoutError) as reason:
                text = str(reason) or f"the limit of {case.limits.seconds:.0f} seconds was reached"
                note = f"Stopped early because {text}."
                case.log(_CONTROLLER, "Stopped early", text, False)
            verdict = overall_verdict(progress.accepted, progress.coverage)
            finish_investigation(
                connection,
                investigation_id,
                verdict,
                progress.accepted + progress.rejected,
                progress.missing,
                note,
            )
            case.log(_CONTROLLER, "Finished", verdict.replace("_", " "))
        except AgentError as error:
            case.log(_CONTROLLER, "Failed", str(error), False)
            set_status(connection, investigation_id, "failed", str(error))
        except Exception:
            logging.exception("Investigation %s failed", investigation_id)
            message = "Something unexpected went wrong. The terminal shows the details."
            set_status(connection, investigation_id, "failed", message)


async def _investigate(case: Casebook, model, progress: _Progress) -> None:
    async with asyncio.timeout(case.limits.seconds):
        plan = await make_plan(case, model)
        case.log("Planner", "Made a plan", " · ".join(plan.steps))
        for query in plan.search_queries:
            if case.evidence_is_full:
                break
            found = case.search(query, found_by="Planner")
            labels = ", ".join(evidence.label for evidence in found)
            case.log("Planner", "Searched", f"{query} → {labels or 'nothing found'}")

        for round_number in range(1, case.limits.rounds + 1):
            before = len(case.evidence)
            await collect_evidence(case, model, plan.steps, progress.missing)
            case.log("Researcher", "Finished collecting", f"{len(case.evidence)} passages")
            if not case.evidence:
                progress.missing = plan.steps
                return
            if round_number > 1 and len(case.evidence) == before:
                return  # nothing new to write about
            await _write_and_verify(case, model, progress)
            if progress.coverage == "ANSWERED":
                return


async def _write_and_verify(case: Casebook, model, progress: _Progress) -> None:
    known = [claim.text for claim in progress.accepted]
    problems = [f"{claim.text} ({claim.reason})" for claim in progress.rejected]
    findings = await write_findings(case, model, known, problems)
    case.log("Researcher", "Wrote findings", f"{len(findings.claims)} claims")

    claims, rejected = check_findings(case, findings.claims)
    gaps = [claim.text for claim in rejected if reports_only_a_gap(claim.text)]
    progress.rejected += rejected
    if findings.claims:
        case.log(
            "Citation checker",
            "Checked every quote",
            f"{len(claims)} claims passed, {len(rejected)} rejected",
        )
    if not claims:
        progress.missing = list(dict.fromkeys(findings.unanswered + gaps)) or progress.missing
        return

    review = await review_claims(case, model, claims, known)
    accepted, rejected = apply_review(case, claims, review)
    case.log("Verifier", "Judged the claims", f"{len(accepted)} accepted, {len(rejected)} rejected")
    progress.accepted += accepted
    progress.rejected += rejected
    progress.missing = list(dict.fromkeys(review.missing + gaps))
    # The Verifier never saw the gaps, so it cannot know that the answer is incomplete.
    progress.coverage = "PARTLY" if gaps and review.question == "ANSWERED" else review.question
