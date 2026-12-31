"""The Planner decides what has to be checked. It does not answer anything."""

from pydantic import BaseModel, Field

from agents.casebook import Casebook
from agents.runtime import run_agent

MAX_STEPS = 6
MAX_QUERIES = 6

INSTRUCTION = """
You are the Planner of a research team that answers questions using only a set of stored sources.
Do not answer the question. Break it into the separate things that have to be checked.

- Include checks that could prove the obvious answer wrong, not only ones that would confirm it.
- For questions about software, check what the code does, not only what its documentation says.
- Give search queries of 2 to 5 specific words. The search matches words, not meanings, so use the
  words a document or programmer would use, and use different words in each query.
"""


class Plan(BaseModel):
    steps: list[str] = Field(description=f"1 to {MAX_STEPS} short checks to carry out")
    search_queries: list[str] = Field(description=f"2 to {MAX_QUERIES} search queries")


async def make_plan(case: Casebook, model) -> Plan:
    prompt = f"Question: {case.question}\n\nAvailable sources:\n{case.show_sources()}"
    plan = await run_agent(case, "Planner", INSTRUCTION, prompt, model, output=Plan)
    return Plan(steps=plan.steps[:MAX_STEPS], search_queries=plan.search_queries[:MAX_QUERIES])
