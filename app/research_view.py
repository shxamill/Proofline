"""Ask a question, watch the investigation, read the report and inspect its evidence."""

import streamlit as st

from app.client import ApiError, call
from app.text import line_range

VERDICTS = {
    "supported": (st.success, "Supported", "The sources answer this question."),
    "partially_supported": (
        st.warning,
        "Partially supported",
        "The sources answer only part of this question, or with conditions.",
    ),
    "conflicting": (
        st.warning,
        "Conflicting evidence",
        "The sources disagree. Proofline does not pick a side.",
    ),
    "not_found": (
        st.info,
        "Not found",
        "The sources do not answer this question. That does not mean the answer is no.",
    ),
}
BADGES = {
    "supported": ("Supported", "green"),
    "partially_supported": ("Partially supported", "orange"),
    "conflicting": ("Conflicting", "red"),
    "rejected": ("Rejected", "gray"),
}


def show(path: str, sources: list[dict]) -> None:
    setup_needed = call("GET", "/status")["setup_needed"]
    if setup_needed:
        st.warning(setup_needed)
    elif not sources:
        st.info("Add a source in the Sources tab first. Proofline only answers from your sources.")
    ready = bool(sources) and not setup_needed

    selection = f"investigation{path}"
    with st.form("ask", clear_on_submit=True):
        question = st.text_area("Research question", max_chars=1000, height=80)
        if st.form_submit_button("Investigate", type="primary", disabled=not ready):
            try:
                started = call("POST", f"{path}/investigations", json={"question": question})
                st.session_state[selection] = started["id"]
            except ApiError as error:
                st.error(str(error))

    history = call("GET", f"{path}/investigations")
    if not history:
        return
    by_id = {item["id"]: item for item in history}
    if st.session_state.get(selection) not in by_id:
        st.session_state[selection] = history[0]["id"]
    investigation_id = st.selectbox(
        "Investigations",
        by_id,
        # Without the status: Streamlit keeps showing the first label, so it would stay "running".
        format_func=lambda key: by_id[key]["question"],
        key=selection,
    )
    report_path = f"{path}/investigations/{investigation_id}"
    if by_id[investigation_id]["status"] in {"queued", "running"}:
        _follow(report_path)
        return
    report = call("GET", report_path)
    _show_report(report, sources)
    if st.button("Delete this investigation"):
        call("DELETE", report_path)
        st.rerun()


def _state(item: dict) -> str:
    if item["status"] == "completed":
        return VERDICTS[item["verdict"]][1].lower()
    return item["status"]


@st.fragment(run_every=1.5)
def _follow(report_path: str) -> None:
    """Refresh only this part of the page while an investigation is running."""
    try:
        report = call("GET", report_path)
    except ApiError as error:
        st.error(str(error))
        return
    if report["status"] not in {"queued", "running"}:
        st.rerun()
    st.info("Waiting for its turn…" if report["status"] == "queued" else "Investigating…")
    _show_timeline(report["events"])


def _show_report(report: dict, sources: list[dict]) -> None:
    st.subheader("Question")
    st.text(report["question"])
    if report["status"] == "failed":
        st.error("This investigation did not finish, so there is no result.")
        st.text(report["note"])
        _show_timeline(report["events"])
        return

    show_box, title, explanation = VERDICTS[report["verdict"]]
    show_box(f"**{title}.** {explanation}")
    if report["note"]:
        st.warning(report["note"])

    accepted = [claim for claim in report["claims"] if claim["status"] != "rejected"]
    rejected = [claim for claim in report["claims"] if claim["status"] == "rejected"]
    if accepted:
        related = report["verdict"] == "not_found"
        st.subheader("Related facts, which do not answer the question" if related else "Findings")
        for claim in accepted:
            _show_claim(claim)
    if report["missing"]:
        st.subheader("Could not be verified")
        st.text("\n".join(f"• {item}" for item in report["missing"]))
    unread = [source for source in sources if source["warning"]]
    if unread:
        with st.expander("Parts of your sources that were not read"):
            st.text("\n".join(f"{source['name']}: {source['warning']}" for source in unread))
    if rejected:
        with st.expander(f"Rejected claims ({len(rejected)})"):
            st.caption("These were proposed but did not survive the checks. Do not rely on them.")
            for claim in rejected:
                _show_claim(claim)
    st.subheader("How this was investigated")
    _show_timeline(report["events"])


def _show_claim(claim: dict) -> None:
    label, color = BADGES[claim["status"]]
    with st.container(border=True):
        st.badge(label, color=color)
        st.text(claim["text"])
        if claim["reason"]:
            st.caption("Why")
            st.text(claim["reason"])
        if claim["status"] != "rejected" and not claim["citations"]:
            st.warning("The source was deleted, so this can no longer be checked.")
        for citation in claim["citations"]:
            _show_citation(citation)


def _show_citation(citation: dict) -> None:
    against = "Against: " if citation["role"] == "conflicts" else ""
    lines = line_range(citation["start_line"], citation["end_line"])
    st.text(f"{against}{citation['source']} · {citation['section']} · {lines}")
    st.code(citation["quote"], language=None, wrap_lines=True)
    with st.expander(f"Inspect evidence {citation['evidence']}"):
        st.text(citation["passage"])
        st.text(f"Version {citation['version'][:12]}")
        if citation["link"]:
            st.link_button("Open the original", citation["link"])


def _show_timeline(events: list[dict]) -> None:
    if not events:
        return
    st.dataframe(
        [
            {
                "Time (UTC)": event["at"][11:19],
                "Who": event["agent"],
                "What": event["action"],
                "Details": event["detail"],
                "Worked": event["ok"],
                # Text, because an empty number would be shown as "None".
                "Seconds": f"{event['duration_ms'] / 1000:.1f}" if event["duration_ms"] else "",
                "Tokens in": _number(event["input_tokens"]),
                "Tokens out": _number(event["output_tokens"]),
            }
            for event in events
        ],
        hide_index=True,
        width="stretch",
    )
    model_calls = [event for event in events if event["input_tokens"] is not None]
    tokens = sum(event["input_tokens"] + (event["output_tokens"] or 0) for event in model_calls)
    st.caption(f"{len(model_calls)} answers from the model, {tokens:,} tokens in total")


def _number(value: int | None) -> str:
    return "" if value is None else str(value)


def show_history(path: str, sources: list[dict]) -> None:
    history = call("GET", f"{path}/investigations")
    answered = sum(item["verdict"] in {"supported", "partially_supported"} for item in history)
    declined = sum(item["verdict"] == "not_found" for item in history)
    values = {
        "Sources": len(sources),
        "Investigations": len(history),
        "Answered, fully or partly": answered,
        "Declined for lack of evidence": declined,
    }
    for column, (label, value) in zip(st.columns(len(values)), values.items(), strict=True):
        column.metric(label, value)
    if history:
        st.dataframe(
            [
                {
                    "Asked (UTC)": item["created_at"].replace("T", " ").rstrip("Z"),
                    "Question": item["question"],
                    "Result": _state(item).capitalize(),
                }
                for item in history
            ],
            hide_index=True,
            width="stretch",
        )
