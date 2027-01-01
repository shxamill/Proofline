"""The Verifier tries to reject the Researcher's claims.

It only sees claims whose quotes Python has already found in the sources. For every claim
it also gets passages from a fresh search that the Researcher had no say in, so that
contradicting evidence has a chance to turn up.
"""

from typing import Literal

from pydantic import BaseModel, Field

from agents.casebook import Casebook
from agents.researcher import Quote
from agents.runtime import run_agent
from database.investigations import Claim

INSTRUCTION = """
You are the Verifier of a research team. Another agent wrote the claims below. Your task is to find
out which ones the evidence does not support. Be strict: a wrong claim that gets through is worse
than a right one that is held back.

The quotes are real. That has been checked. You judge whether they prove the claim, using only the
passages shown and never your own knowledge.

First say whether the claim reports missing information: that the sources or the evidence do not
mention, specify or contain something. "The price is not specified" does. "There is no backup
server" does not, because it is about the world and not about the sources.

Then give each claim one status:
- SUPPORTED: the quotes, read in their surroundings, prove the whole claim exactly as worded.
- PARTIALLY_SUPPORTED: they prove part of it, or it leaves out an important condition.
- CONFLICTING: another passage shown contradicts the claim. Give the id of that passage and copy the
  contradicting words from it exactly.
- NOT_SUPPORTED: anything else, including evidence that is only related to the claim.

Compare the claims with each other too. If two of them cannot both be true, both are CONFLICTING,
even when each has a perfect quote. For each one, copy the contradicting quote from the passage of
the other. Different versions, or a plan and the present, do not contradict each other.

Watch for these mistakes: treating plans as finished work, mixing up versions, swapping similar
terms such as hashing and encryption, turning "some" into "all", treating documentation as
proof of what the code does, and treating a missing mention as proof that something does not exist.

Then judge how far the claims that survive, together with the ones already verified, answer the
question itself: ANSWERED, PARTLY or NOT_ANSWERED. Claims can all be true and still not answer it.
List what is still missing.

Keep every reason to one or two short sentences, and every missing item to one.
"""


class Verdict(BaseModel):
    claim_number: int
    # Asked before the status. "The price is not specified" is true, so a model calls it supported.
    reports_missing_information: bool
    status: Literal["SUPPORTED", "PARTIALLY_SUPPORTED", "CONFLICTING", "NOT_SUPPORTED"]
    reason: str = Field(description="One or two plain sentences")
    contradicting_quotes: list[Quote] = Field(description="Only for CONFLICTING, otherwise empty")


class Review(BaseModel):
    verdicts: list[Verdict]
    question: Literal["ANSWERED", "PARTLY", "NOT_ANSWERED"]
    missing: list[str] = Field(description="What still needs evidence; empty if nothing")


async def review_claims(case: Casebook, model, claims: list[Claim], known: list[str]) -> Review:
    parts = [f"Question: {case.question}"]
    if known:
        parts.append("Already verified:\n" + "\n".join(f"- {text}" for text in known))
    shown = set()
    for number, claim in enumerate(claims, start=1):
        parts.append(f"Claim {number}: {claim.text}")
        for quote in claim.supports:
            shown.add(quote.evidence.label)
            parts.append(
                f'Quote from {quote.evidence.label}: "{quote.quote}"\nIn its surroundings:'
            )
            parts.append(
                case.show(
                    quote.evidence.label,
                    quote.evidence.source_name,
                    quote.evidence.section,
                    case.nearby_text(quote.evidence, quote.start_line, quote.end_line),
                )
            )

    others = {}
    for claim in claims:
        for evidence in case.search(claim.text, found_by="Verifier", limit=3):
            if evidence.label not in shown:
                others[evidence.label] = evidence
    case.log("Verifier", "Searched for contradicting evidence", ", ".join(others) or "nothing new")
    if others:
        parts.append("Other passages about the same subjects:")
        parts.append(case.show_evidence(list(others.values())))
    return await run_agent(case, "Verifier", INSTRUCTION, "\n\n".join(parts), model, output=Review)
