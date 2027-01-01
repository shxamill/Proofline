"""The evaluation runner itself, with a scripted model. These are not evaluation results."""

import pytest
from google.genai.errors import ClientError

from agents.runtime import AgentError
from evaluations import reports, run_agents
from evaluations.dataset import load_cases
from evaluations.run_agents import run
from tests.scripted_model import ScriptedModel, finding, findings, plan, review, verdict

PORT = next(case for case in load_cases() if case.id == "fact-port")
USERS = next(case for case in load_cases() if case.id == "missing-users")


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(reports, "FOLDER", tmp_path)
    monkeypatch.setattr(run_agents, "FOLDER", tmp_path)


def label_of(prompt: str, text: str) -> str:
    """Find the evidence id of the passage that contains the text."""
    before = prompt[: prompt.index(text)]
    return before.rsplit('id="', 1)[1].split('"')[0]


def write(prompt):
    if "registered" in prompt.split("\n")[0]:
        return findings(unanswered=("The number of users",))
    quote = "listens on port 4000"
    return findings(
        finding("The server listens on port 4000.", (label_of(prompt, quote), quote)),
        finding("It is fast.", ("E1", "this quote was made up")),
    )


def model():
    return ScriptedModel(
        replies={
            "basic": [{"claims": ["It listens on port 3000."]}],
            "plan": [plan("server port listens", "registered users")],
            "collect": ["DONE"],
            "write": [write],
            "verify": [review(verdict(1, "SUPPORTED"))],
        },
        requests=[],
    )


def test_the_three_versions_are_scored_differently():
    report = run([PORT, USERS], ["basic", "rag", "full"], model(), "test")
    passed = {(case["config"], case["id"]): case["passed"] for case in report["cases"]}
    assert passed == {
        ("basic", "fact-port"): False,
        ("rag", "fact-port"): True,
        ("full", "fact-port"): True,
        ("basic", "missing-users"): False,
        ("rag", "missing-users"): True,
        ("full", "missing-users"): True,
    }
    rows = {row["Version"][0]: row for row in report["summary"]}
    assert rows["B"]["Citations that are real"] == "1/2", "nothing removes the invented quote"
    assert rows["C"]["Citations that are real"] == "1/1", "the citation checker removed it"
    assert rows["C"]["Model calls (mean)"] > rows["B"]["Model calls (mean)"]


@pytest.mark.parametrize(("config", "step"), [("basic", "basic"), ("full", "plan")])
def test_an_unusable_answer_is_a_failure_and_the_run_goes_on(config, step):
    broken = model()
    broken.replies[step] = ["not JSON"]
    report = run([PORT, USERS], [config], broken, "test")
    assert [case["passed"] for case in report["cases"]] == [False, False]
    assert "usable answer" in report["cases"][1]["problem"]


def test_an_interrupted_run_continues_where_it_stopped():
    broken = model()
    limit = ClientError(429, {"error": {"message": "quota"}})
    broken.replies["basic"] = [{"claims": ["Port 4000."]}, limit]
    with pytest.raises(AgentError, match="usage limit"):
        run([PORT, USERS], ["basic"], broken, "test")
    assert len(reports.load_report_file("test")["cases"]) == 1

    again = model()
    assert len(run([PORT, USERS], ["basic"], again, "test")["cases"]) == 2
    assert again.count("basic") == 1
