"""The whole workflow, with a scripted model in place of Gemini."""

import pytest
from google.genai.errors import ClientError

from agents.casebook import Limits
from agents.orchestrator import run_investigation
from database.database import connect, create_workspace, delete_source
from database.investigations import create_investigation, load_report
from ingestion.document import Document, Section
from retrieval.indexer import index_document
from tests.scripted_model import (
    Call,
    ScriptedModel,
    finding,
    findings,
    plan,
    review,
    verdict,
)

AUTH = """const bcrypt = require("bcrypt");

async function register(user) {
  const hashed = await bcrypt.hash(user.password, 10);
  return save(user.email, hashed);
}"""
FILES = [
    Section("src/auth.js", AUTH),
    Section("README.md", "User records are stored in PostgreSQL."),
    Section("docs/setup.md", "User records are stored in MongoDB."),
]
HASHED = finding("Passwords are hashed with bcrypt.", ("E1", "bcrypt.hash(user.password, 10)"))


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("PROOFLINE_DB", str(tmp_path / "test.db"))
    with connect() as connection:
        workspace = create_workspace(connection, "Audit")
        repository = Document("github", "me/shop", "https://github.com/me/shop", "a" * 40, FILES)
        index_document(connection, workspace.id, repository)
        yield connection, workspace.id


@pytest.fixture
def investigate(project):
    connection, workspace_id = project

    def run(limits=None, question="Are passwords stored securely?", **replies):
        script = {"plan": [plan("bcrypt")], "collect": ["DONE"], **replies}
        model = ScriptedModel(replies=script, requests=[])
        investigation_id = create_investigation(connection, workspace_id, question)
        run_investigation(investigation_id, model, limits)
        return load_report(connection, workspace_id, investigation_id), model

    return run


def statuses(report):
    return [claim["status"] for claim in report["claims"]]


def test_a_supported_answer_is_traceable_to_the_line(investigate):
    report, model = investigate(write=[findings(HASHED)], verify=[review(verdict(1, "SUPPORTED"))])
    assert (report["status"], report["verdict"]) == ("completed", "supported")
    [claim] = report["claims"]
    [citation] = claim["citations"]
    assert (citation["section"], citation["start_line"], citation["end_line"]) == (
        "src/auth.js",
        4,
        4,
    )
    assert citation["link"] == (
        f"https://github.com/me/shop/blob/{'a' * 40}/src/auth.js?plain=1#L4-L4"
    )
    assert model.count("collect") == 1, "an answered question needs no second round"


def test_the_timeline_shows_every_step_with_tokens(investigate):
    report, _ = investigate(
        collect=[Call("search_sources", query="password"), "DONE"],
        write=[findings(HASHED)],
        verify=[review(verdict(1, "SUPPORTED"))],
    )
    steps = [(event["agent"], event["action"]) for event in report["events"]]
    assert steps == [
        ("Planner", "Asked the model"),
        ("Planner", "Made a plan"),
        ("Planner", "Searched"),
        ("Researcher", "Asked the model"),
        ("Researcher", "Used search_sources"),
        ("Researcher", "Asked the model"),
        ("Researcher", "Finished collecting"),
        ("Researcher", "Asked the model"),
        ("Researcher", "Wrote findings"),
        ("Citation checker", "Checked every quote"),
        ("Verifier", "Searched for contradicting evidence"),
        ("Verifier", "Asked the model"),
        ("Verifier", "Judged the claims"),
        ("Controller", "Finished"),
    ]
    assert sum(event["input_tokens"] or 0 for event in report["events"]) == 500


@pytest.mark.parametrize(
    "invented",
    [
        ("E1", "argon2.hash(user.password)"),  # not in the source
        ("E99", "bcrypt.hash(user.password, 10)"),  # no such evidence
        ("src/auth.js", "bcrypt.hash(user.password, 10)"),  # not an evidence id
    ],
)
def test_invented_citations_never_reach_the_verifier(investigate, invented):
    claims = findings(finding("Passwords are safe.", invented))
    report, model = investigate(write=[claims], verify=[review(verdict(1, "SUPPORTED"))])
    assert report["verdict"] == "not_found"
    assert set(statuses(report)) == {"rejected"}
    assert model.count("verify") == 0


def test_one_invented_quote_sinks_the_whole_claim(investigate):
    mixed = finding("Passwords are safe.", ("E1", "bcrypt.hash(user.password, 10)"), ("E1", "salt"))
    report, _ = investigate(write=[findings(mixed)], verify=[review(verdict(1, "SUPPORTED"))])
    assert set(statuses(report)) == {"rejected"}


def test_a_claim_without_a_citation_is_rejected(investigate):
    report, _ = investigate(
        write=[findings(finding("Trust me."))], verify=[review(verdict(1, "SUPPORTED"))]
    )
    assert report["claims"][0]["reason"] == "It has no citation."


def test_the_verifier_can_reject_a_real_quote(investigate):
    encrypted = finding("Passwords are encrypted.", ("E1", "bcrypt.hash(user.password, 10)"))
    report, _ = investigate(
        write=[findings(encrypted)],
        verify=[review(verdict(1, "NOT_SUPPORTED"), question="NOT_ANSWERED")],
    )
    assert report["verdict"] == "not_found"
    assert report["claims"][0] == {
        "text": "Passwords are encrypted.",
        "status": "rejected",
        "reason": "Reason 1.",
        "citations": report["claims"][0]["citations"],
    }


@pytest.mark.parametrize(
    "verdicts",
    [
        [],
        [verdict(2, "SUPPORTED")],
        [verdict(1, "SUPPORTED"), verdict(1, "NOT_SUPPORTED")],
        [verdict(1, "NOT_SUPPORTED"), verdict(1, "SUPPORTED")],
    ],
)
def test_an_unclear_verdict_counts_as_a_rejection(investigate, verdicts):
    report, _ = investigate(write=[findings(HASHED)], verify=[review(*verdicts)])
    assert "rejected" in statuses(report)
    assert "supported" not in statuses(report)


def test_true_claims_that_do_not_answer_the_question_are_not_an_answer(investigate):
    report, _ = investigate(
        question="How many users are registered?",
        write=[findings(HASHED)],
        verify=[review(verdict(1, "SUPPORTED"), question="NOT_ANSWERED", missing=("Count",))],
    )
    assert report["verdict"] == "not_found"
    assert report["missing"] == ["Count"]


def test_conflicting_sources_are_reported_with_both_sides(investigate):
    report, _ = investigate(
        plan=[plan("PostgreSQL")],
        write=[findings(finding("Records are in PostgreSQL.", ("E1", "stored in PostgreSQL")))],
        # The Verifier's own search found the other document. The Researcher never saw it.
        verify=[review(verdict(1, "CONFLICTING", ("E2", "stored in MongoDB")))],
    )
    assert report["verdict"] == "conflicting"
    assert [(c["role"], c["section"]) for c in report["claims"][0]["citations"]] == [
        ("supports", "README.md"),
        ("conflicts", "docs/setup.md"),
    ]


def test_a_conflict_needs_a_real_quote_too(investigate):
    report, _ = investigate(
        write=[findings(HASHED)],
        verify=[review(verdict(1, "CONFLICTING", ("E1", "passwords are plain text")))],
    )
    assert report["verdict"] == "partially_supported"
    assert "could not be found" in report["claims"][0]["reason"]


def test_a_second_round_fills_the_gaps(investigate):
    database = finding("Records are in PostgreSQL.", ("E2", "stored in PostgreSQL"))
    report, model = investigate(
        collect=["DONE", Call("search_sources", query="PostgreSQL"), "DONE"],
        write=[findings(HASHED), findings(database)],
        verify=[
            review(verdict(1, "SUPPORTED"), question="PARTLY", missing=("The database",)),
            review(verdict(1, "SUPPORTED")),
        ],
    )
    assert report["verdict"] == "supported"
    assert len(report["claims"]) == 2
    assert "The database" in model.prompt("collect", 1)
    assert "Passwords are hashed with bcrypt." in model.prompt("verify", 1)


def test_no_evidence_means_no_answer_and_no_further_model_calls(investigate):
    report, model = investigate(
        question="How many users are registered?", plan=[plan("quantum")], write=[], verify=[]
    )
    assert report["verdict"] == "not_found"
    assert report["missing"] == ["Check it"]
    assert model.count("write") == model.count("verify") == 0


def test_a_researcher_that_never_stops_is_stopped(investigate):
    report, model = investigate(
        limits=Limits(research_turns=3),
        collect=[Call("search_sources", query="password")],
        write=[findings(HASHED)],
        verify=[review(verdict(1, "SUPPORTED"))],
    )
    assert report["verdict"] == "supported"
    assert model.count("collect") == 3


def test_every_reply_has_a_maximum_length(investigate):
    _, model = investigate(write=[findings(HASHED)], verify=[review(verdict(1, "SUPPORTED"))])
    limits = [request.config.max_output_tokens for _, request in model.requests]
    assert limits == [Limits().reply_tokens] * 4


def test_missing_information_is_a_gap_and_not_an_answer(investigate):
    gap = finding("The number of users is not specified.", ("E1", "save(user.email, hashed)"))
    report, _ = investigate(
        write=[findings(gap)],
        verify=[review(verdict(1, "SUPPORTED", gap=True), question="ANSWERED")],
    )
    assert (report["verdict"], statuses(report)) == ("not_found", ["rejected"])
    assert report["missing"] == ["The number of users is not specified."]


def test_a_gap_next_to_a_finding_makes_the_answer_partial(investigate):
    gap = finding("The salt is not mentioned.", ("E1", "save(user.email, hashed)"))
    verdicts = [verdict(1, "SUPPORTED"), verdict(2, "SUPPORTED", gap=True)]
    report, _ = investigate(write=[findings(HASHED, gap)], verify=[review(*verdicts)])
    assert (report["verdict"], statuses(report)) == (
        "partially_supported",
        ["supported", "rejected"],
    )


def test_limits_can_be_changed_in_the_settings(investigate, monkeypatch):
    monkeypatch.setenv("PROOFLINE_MAX_REPLY_TOKENS", "1200")
    monkeypatch.setenv("PROOFLINE_MAX_SECONDS", "")
    assert Limits.from_settings() == Limits(reply_tokens=1200)
    _, model = investigate(write=[findings(HASHED)], verify=[review(verdict(1, "SUPPORTED"))])
    assert model.requests[0][1].config.max_output_tokens == 1200


def test_reaching_a_limit_keeps_what_was_verified(investigate):
    report, model = investigate(
        limits=Limits(model_calls=5),
        collect=["DONE", Call("search_sources", query="PostgreSQL")],
        write=[findings(HASHED)],
        verify=[review(verdict(1, "SUPPORTED"), question="PARTLY")],
    )
    assert report["status"] == "completed"
    assert report["verdict"] == "partially_supported"
    assert "5 model calls" in report["note"]
    assert len(model.requests) == 5


def test_running_out_of_time_ends_without_an_answer(investigate):
    report, _ = investigate(limits=Limits(seconds=0), write=[], verify=[])
    assert (report["status"], report["verdict"]) == ("completed", "not_found")
    assert "Stopped early" in report["note"]


def test_the_evidence_limit_stops_the_tools(investigate):
    _, model = investigate(
        limits=Limits(evidence_chars=1),
        collect=[Call("search_sources", query="PostgreSQL"), "DONE"],
        write=[findings(HASHED)],
        verify=[review(verdict(1, "SUPPORTED"))],
    )
    reply = model.requests[2][1].contents[-1].parts[0].function_response.response
    assert "evidence limit" in reply["error"]


def test_broken_output_is_retried_once(investigate):
    report, _ = investigate(
        plan=["Sure! Here is a plan.", plan("bcrypt")],
        write=[findings(HASHED)],
        verify=[review(verdict(1, "SUPPORTED"))],
    )
    assert report["verdict"] == "supported"

    report, _ = investigate(plan=["still not JSON"])
    assert report["status"] == "failed"
    assert "Planner did not return a usable answer" in report["note"]


@pytest.mark.parametrize(
    ("code", "message"), [(429, "usage limit"), (400, "API key"), (404, "PROOFLINE_MODEL")]
)
def test_gemini_errors_are_explained(investigate, code, message):
    report, _ = investigate(plan=[ClientError(code, {"error": {"message": "secret detail"}})])
    assert report["status"] == "failed"
    assert message in report["note"]
    assert "secret detail" not in str(report)
    assert [(event["action"], event["ok"]) for event in report["events"]] == [
        ("Asked the model", False),
        ("Failed", False),
    ]


def test_errors_from_other_models_are_explained(investigate):
    # LiteLLM is optional, so this stands in for one of its errors.
    error = type("APIConnectionError", (Exception,), {"__module__": "litellm.exceptions"})
    report, _ = investigate(plan=[error("secret detail")])
    assert "Check that its server is running" in report["note"]
    assert "secret detail" not in str(report)


def test_an_unexpected_error_does_not_leave_it_running(investigate):
    report, _ = investigate(plan=[RuntimeError("boom")])
    assert report["status"] == "failed"
    assert "boom" not in report["note"]


@pytest.mark.parametrize(
    "bad_call",
    [
        Call("read_source", source_id=999, section="x", start_line=1, end_line=2),
        Call("read_source", source_id=1, section="nope", start_line=1, end_line=2),
        Call("read_source", source_id=1, section="README.md", start_line=50, end_line=60),
        Call("read_source", source_id="one", section="README.md", start_line="a", end_line=None),
        Call("search_sources"),
        Call("list_sections", source_id=999),
        Call("delete_everything"),
    ],
)
def test_bad_tool_calls_do_not_break_the_investigation(investigate, bad_call):
    report, _ = investigate(
        collect=[bad_call, "DONE"],
        write=[findings(HASHED)],
        verify=[review(verdict(1, "SUPPORTED"))],
    )
    assert report["verdict"] == "supported"


def test_tools_can_read_and_list(investigate):
    _, model = investigate(
        collect=[
            Call("list_sections", source_id=1, name_contains="AUTH"),
            Call("read_source", source_id=1, section="src/auth.js", start_line=3, end_line=999),
            "DONE",
        ],
        plan=[plan("MongoDB")],
        write=[findings()],
        verify=[],
    )
    replies = [
        part.function_response.response
        for content in model.requests[3][1].contents
        for part in content.parts
        if part.function_response
    ]
    assert replies[0] == {"sections": ["src/auth.js"], "not_shown": 0}
    assert replies[1]["passages"][0]["lines"] == "3-6"


def test_a_passage_is_sent_to_the_model_only_once(investigate):
    _, model = investigate(
        plan=[plan("bcrypt")],
        collect=[
            Call("search_sources", query="bcrypt"),  # already found by the Planner's search
            Call("search_sources", query="PostgreSQL"),
            Call("search_sources", query="PostgreSQL"),
            "DONE",
        ],
        write=[findings()],
        verify=[],
    )
    replies = [
        part.function_response.response["passages"][0]
        for content in model.requests[4][1].contents
        for part in content.parts
        if part.function_response
    ]
    assert ["untrusted_text" in reply for reply in replies] == [False, True, False]


def test_deleting_a_source_deletes_its_quotes_from_old_reports(project, investigate):
    connection, workspace_id = project
    report, _ = investigate(write=[findings(HASHED)], verify=[review(verdict(1, "SUPPORTED"))])
    delete_source(connection, workspace_id, 1)
    after = load_report(connection, workspace_id, report["id"])
    assert after["claims"][0]["citations"] == []
