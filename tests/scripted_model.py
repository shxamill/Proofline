"""A stand-in for Gemini that says exactly what a test tells it to.

It runs through the real ADK, so agents, tools, callbacks and limits are all genuine. Only
the intelligence is fake. That is the point: it lets us test how Proofline copes with a
model that lies, loops or breaks, which a real model does only now and then.
"""

import json
from collections.abc import Callable

from google.adk.models import BaseLlm, LlmResponse
from google.genai import types


class Call:
    """Reply with a tool call instead of text."""

    def __init__(self, tool: str, **arguments):
        self.tool = tool
        self.arguments = arguments


class ScriptedModel(BaseLlm):
    """`replies` maps an agent's step to its replies, used in order. The last one repeats.

    A reply is a dict (sent as JSON), a str, a Call, an exception to raise, or a function
    that receives the prompt and returns one of those.
    """

    model: str = "scripted"
    replies: dict[str, list]
    requests: list = []

    async def generate_content_async(self, llm_request, stream=False):
        step = self._step(llm_request)
        self.requests.append((step, llm_request))
        queue = self.replies[step]
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, Callable):
            reply = reply(prompt_of(llm_request))
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, Call):
            part = types.Part(
                function_call=types.FunctionCall(name=reply.tool, args=reply.arguments)
            )
        else:
            part = types.Part(text=reply if isinstance(reply, str) else json.dumps(reply))
        yield LlmResponse(
            content=types.Content(role="model", parts=[part]),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=100, candidates_token_count=10
            ),
        )

    @staticmethod
    def _step(request) -> str:
        instruction = str(request.config.system_instruction)
        for step, phrase in {
            "basic": "about the software project",
            "plan": "You are the Planner",
            "collect": "collect evidence with your tools",
            "write": "Write the findings",
            "verify": "You are the Verifier",
        }.items():
            if phrase in instruction:
                return step
        raise AssertionError(f"unknown agent: {instruction[:80]}")

    def count(self, step: str) -> int:
        return sum(name == step for name, _ in self.requests)

    def prompt(self, step: str, number: int = 0) -> str:
        return prompt_of([request for name, request in self.requests if name == step][number])


def prompt_of(request) -> str:
    return request.contents[0].parts[0].text


def plan(*queries: str) -> dict:
    return {"steps": ["Check it"], "search_queries": list(queries)}


def finding(claim: str, *quotes: tuple[str, str]) -> dict:
    return {
        "claim": claim,
        "citations": [{"evidence_id": label, "quote": quote} for label, quote in quotes],
    }


def findings(*claims: dict, unanswered: tuple[str, ...] = ()) -> dict:
    return {"claims": list(claims), "unanswered": list(unanswered)}


def verdict(number: int, status: str, *quotes: tuple[str, str], gap: bool = False) -> dict:
    return {
        "claim_number": number,
        "reports_missing_information": gap,
        "status": status,
        "reason": f"Reason {number}.",
        "contradicting_quotes": [{"evidence_id": e, "quote": q} for e, q in quotes],
    }


def review(*verdicts: dict, question: str = "ANSWERED", missing: tuple[str, ...] = ()) -> dict:
    return {"verdicts": list(verdicts), "question": question, "missing": list(missing)}
