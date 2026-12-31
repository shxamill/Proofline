"""Add and read sources, search them, and check a citation by hand."""

import streamlit as st

from app.client import ApiError, call
from app.text import line_range

KINDS = {"pdf": "PDF", "github": "GitHub repository", "web": "Web page"}


def show_sources(path: str, sources: list[dict]) -> None:
    pdf, github, web = st.columns(3)
    with pdf, st.form("add_pdf", clear_on_submit=True):
        files = st.file_uploader("PDF documents", type="pdf", accept_multiple_files=True)
        if st.form_submit_button("Add PDFs"):
            for file in files:
                upload = {"file": (file.name, file.getvalue(), "application/pdf")}
                _add(sources, f"{path}/sources/pdf", file.name, files=upload)
    with github, st.form("add_github", clear_on_submit=True):
        url = st.text_input(
            "Public GitHub repository", placeholder="https://github.com/owner/repository"
        )
        if st.form_submit_button("Add repository"):
            with st.spinner("Reading the repository…"):
                _add(sources, f"{path}/sources/github", url, json={"url": url})
    with web, st.form("add_web", clear_on_submit=True):
        url = st.text_input("Public web page", placeholder="https://example.com/guide")
        if st.form_submit_button("Add web page"):
            with st.spinner("Reading the page…"):
                _add(sources, f"{path}/sources/web", url, json={"url": url})

    if not sources:
        st.info("No sources yet. Add a PDF, a repository or a web page to begin.")
        return
    st.dataframe(
        [
            {
                "Source": source["name"],
                "Type": KINDS[source["kind"]],
                "Version": source["version"][:12],
                "Added (UTC)": source["added_at"].replace("T", " ").rstrip("Z"),
                "Not read": source["warning"],
            }
            for source in sources
        ],
        hide_index=True,
        width="stretch",
    )
    _read_source(path, sources)


def _add(sources: list[dict], path: str, name: str, **options) -> None:
    try:
        sources.append(call("POST", path, **options))
    except ApiError as error:
        st.error("This could not be added:")
        st.text(f"{name}\n{error}")


def _read_source(path: str, sources: list[dict]) -> None:
    source = st.selectbox("Read a source", sources, format_func=lambda s: s["name"], key="read")
    source_path = f"{path}/sources/{source['id']}"
    if source["warning"]:
        st.warning(
            "Proofline cannot search or cite the parts it could not read, so evidence may be "
            "missing."
        )
        st.text(source["warning"])
    names = call("GET", f"{source_path}/sections")
    name = st.selectbox("Page or file", names, key=f"read_section_{source['id']}")
    text = call("GET", f"{source_path}/section", params={"name": name})["text"]
    with st.container(border=True, height=500):
        if source["kind"] == "github" and text:
            st.code(text, language=None, line_numbers=True)
        else:
            st.text(text or "(no text here)")
    if st.button("Delete this source"):
        call("DELETE", source_path)
        st.rerun()


def show_search(path: str) -> None:
    question = st.text_input("What are you looking for?", key="question", max_chars=1000)
    if not question.strip():
        return
    result = call("GET", f"{path}/search", params={"q": question})
    if result["missing_terms"]:
        st.warning(f"Not found anywhere in this workspace: {', '.join(result['missing_terms'])}")
    if not result["hits"]:
        st.info("No matching passages. That means nothing was found, not that the answer is no.")
        return
    st.caption(
        "Passages ranked by matching words. A match is a place to look, not yet proof of anything."
    )
    for hit in result["hits"]:
        with st.container(border=True):
            st.text(
                f"{hit['source_name']} · {hit['section']} · "
                f"{line_range(hit['start_line'], hit['end_line'])}\n"
                f"Matched: {', '.join(hit['matched_terms'])}"
            )
            st.text(hit["text"])


def show_citation_check(path: str, sources: list[dict]) -> None:
    if not sources:
        st.info("Add a source first.")
        return
    source = st.selectbox("Source", sources, format_func=lambda s: s["name"], key="cite")
    names = call("GET", f"{path}/sources/{source['id']}/sections")
    with st.form("citation"):
        section = st.selectbox("Page or file", names, key=f"cite_section_{source['id']}")
        quote = st.text_area("Exact quote", key="cite_quote")
        submitted = st.form_submit_button("Check citation")
    if not submitted:
        return
    body = {"source_id": source["id"], "section": section, "quote": quote}
    result = call("POST", f"{path}/citations/check", json=body)
    if result["passed"]:
        lines = line_range(result["start_line"], result["end_line"])
        st.success(f"The quote was found. {lines}.")
        st.caption("The quote is real. Whether it supports a claim is still for you to judge.")
    else:
        st.error("Citation rejected.")
        st.text(result["reason"])
        if result["found_in"]:
            st.text(f"It does appear in: {', '.join(result['found_in'][:10])}")
