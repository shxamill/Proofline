"""Decide what happens to each claim. The agents propose; this code decides.

Everything here fails closed: a claim that was not clearly approved is rejected.
"""

from agents.casebook import Casebook
from agents.researcher import Finding, Quote
from agents.verifier import Review
from database.investigations import (
    CONFLICTING,
    NOT_FOUND,
    PARTIALLY_SUPPORTED,
    REJECTED,
    SUPPORTED,
    CheckedQuote,
    Claim,
)
from verification.citation_checker import Citation, check_citation

_ACCEPTED = {
    "SUPPORTED": SUPPORTED,
    "PARTIALLY_SUPPORTED": PARTIALLY_SUPPORTED,
    "CONFLICTING": CONFLICTING,
}


def check_quote(case: Casebook, quote: Quote) -> tuple[CheckedQuote | None, str]:
    """Look the quote up in the stored source. Returns the match, or the reason there is none."""
    evidence = case.evidence.get(quote.evidence_id.strip())
    if evidence is None:
        return None, f"It cites {quote.evidence_id}, which is not evidence that was collected."
    citation = Citation(
        evidence.source_id, evidence.version, evidence.section, quote.quote, evidence.start_line
    )
    result = check_citation(case.connection, case.workspace_id, citation)
    if not result.passed:
        return None, f"{evidence.label}: {result.reason}"
    return CheckedQuote(evidence, quote.quote, result.start_line, result.end_line), ""


def check_findings(case: Casebook, findings: list[Finding]) -> tuple[list[Claim], list[Claim]]:
    """Layer 1. Split findings into claims with only real quotes, and rejected claims."""
    passed, rejected = [], []
    for finding in findings:
        checked = [check_quote(case, quote) for quote in finding.citations]
        problems = [problem for _, problem in checked if problem]
        if problems or not checked:
            # One invented quote is enough. A claim built on it cannot be trusted.
            reason = " ".join(problems) or "It has no citation."
            rejected.append(Claim(finding.claim, REJECTED, reason))
        else:
            passed.append(Claim(finding.claim, REJECTED, "", supports=[c for c, _ in checked]))
    return passed, rejected


def apply_review(
    case: Casebook, claims: list[Claim], review: Review
) -> tuple[list[Claim], list[Claim]]:
    """Layer 2. Split claims into accepted and rejected, following the Verifier's verdicts."""
    verdicts = {}
    for verdict in review.verdicts:
        # If a claim gets two verdicts we cannot tell which one is meant.
        verdicts[verdict.claim_number] = None if verdict.claim_number in verdicts else verdict

    accepted, rejected = [], []
    for number, claim in enumerate(claims, start=1):
        verdict = verdicts.get(number)
        if verdict is None:
            claim.reason = "The Verifier did not give a clear verdict on this claim."
            rejected.append(claim)
            continue
        if verdict.reports_missing_information:
            # Missing information is never proof, whatever status it got. List it as a gap.
            claim.reason = "It only says that something is missing, which a quote cannot prove."
            rejected.append(claim)
            if claim.text not in review.missing:
                review.missing.append(claim.text)
            if review.question == "ANSWERED":
                review.question = "PARTLY"
            continue
        claim.reason = verdict.reason
        claim.status = _ACCEPTED.get(verdict.status, REJECTED)
        if claim.status == CONFLICTING:
            checked = [check_quote(case, quote)[0] for quote in verdict.contradicting_quotes]
            claim.conflicts = [quote for quote in checked if quote]
            if not claim.conflicts:
                claim.status = PARTIALLY_SUPPORTED
                claim.reason += " (The contradicting quote could not be found in the source.)"
        (rejected if claim.status == REJECTED else accepted).append(claim)
    return accepted, rejected


def overall_verdict(accepted: list[Claim], coverage: str) -> str:
    """Sum up the investigation. `coverage` is the Verifier's judgement of the answer."""
    if any(claim.status == CONFLICTING for claim in accepted):
        return CONFLICTING
    if not accepted or coverage == "NOT_ANSWERED":
        return NOT_FOUND
    if coverage == "ANSWERED" and all(claim.status == SUPPORTED for claim in accepted):
        return SUPPORTED
    return PARTIALLY_SUPPORTED
