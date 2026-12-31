"""The Researcher collects evidence with tools, then writes findings from that evidence only.

These are two separate steps. While collecting, it has tools but its words are ignored.
While writing, it has the evidence but no tools. This way running out of tool calls never
costs us the answer.
"""

from pydantic import BaseModel, Field

from agents.casebook import Casebook
from agents.runtime import run_agent
from tools.research_tools import ResearchTools

COLLECT_INSTRUCTION = """
You are the Researcher of a team that answers questions using only a set of stored sources.
Your task now is to collect evidence with your tools, not to write an answer.

- Look at the passages already found, then search and read whatever is still missing.
- Read around a passage when its meaning depends on the lines before or after it.
- Look for evidence against the likely answer too, and for sources that disagree.
- If a search finds nothing, try other words. If several fail, accept that it is not there.
- Stop as soon as you have enough, by replying with the single word DONE.
"""

WRITE_INSTRUCTION = """
You are the Researcher of a team that answers questions using only the evidence below.
Write the findings that answer the question.

- Each claim states one single fact, in one plain sentence that makes sense on its own.
- The first claim answers the question as directly as the evidence allows.
- Give every claim at least one citation: the id of the passage, and a quote copied from it exactly,
  character for character. Quote the shortest part that proves the claim. Never join separate parts
  and never use "...".
- Use only what the passages say. Do not use what you already know, and do not guess.
- Say exactly what the evidence says. "Planned" is not "supported", "hashed" is not "encrypted", and
  a document mentioning a feature does not show that the feature works.
- If sources disagree, write a claim for each side.
- Not finding something does not prove it is absent. List it under "unanswered" instead.
- If the evidence does not answer the question, return no claims and explain under "unanswered".
"""


class Quote(BaseModel):
    evidence_id: str = Field(description='The id of the passage, such as "E3"')
    quote: str = Field(description="Words copied exactly from that passage")


class Finding(BaseModel):
    claim: str
    citations: list[Quote]


class Findings(BaseModel):
    claims: list[Finding]
    unanswered: list[str] = Field(
        description="Parts of the question that the evidence does not answer"
    )


async def collect_evidence(case: Casebook, model, steps: list[str], missing: list[str]) -> None:
    prompt = f"Question: {case.question}\n\nThings to check:\n{_bullets(steps)}\n\n"
    if missing:
        prompt += f"Still missing after the first round, so focus on this:\n{_bullets(missing)}\n\n"
    prompt += f"Available sources:\n{case.show_sources()}\n\n"
    prompt += f"Passages already found:\n{_evidence(case)}"
    await run_agent(
        case,
        "Researcher",
        COLLECT_INSTRUCTION,
        prompt,
        model,
        tools=ResearchTools(case).all(),
        max_turns=case.limits.research_turns,
    )


async def write_findings(case: Casebook, model, known: list[str], problems: list[str]) -> Findings:
    prompt = f"Question: {case.question}\n\nEvidence:\n{_evidence(case)}"
    if known:
        prompt += f"\n\nAlready verified, so do not repeat these claims:\n{_bullets(known)}"
    if problems:
        prompt += f"\n\nEarlier claims were rejected. Do not repeat them:\n{_bullets(problems)}"
    findings = await run_agent(
        case, "Researcher", WRITE_INSTRUCTION, prompt, model, output=Findings
    )
    findings.claims = findings.claims[: case.limits.claims]
    return findings


def _evidence(case: Casebook) -> str:
    return case.show_evidence(list(case.evidence.values())) or "(none)"


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)
