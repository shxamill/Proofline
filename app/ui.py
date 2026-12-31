"""Proofline's screen. Run with: streamlit run app/ui.py

Document text is untrusted. It is only ever shown with st.text, never st.markdown,
so a PDF cannot add links, images or formatting to the page.
"""

import sqlite3
import sys
from pathlib import Path

import streamlit as st

# Streamlit puts app/ on the import path, not the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database.database import (  # noqa: E402
    Source,
    Workspace,
    connect,
    create_workspace,
    delete_source,
    delete_workspace,
    get_pages,
    list_sources,
    list_workspaces,
)
from ingestion.pdf_reader import PdfError  # noqa: E402
from retrieval.indexer import DuplicateSourceError, index_pdf  # noqa: E402
from retrieval.search import search  # noqa: E402
from verification.citation_checker import Citation, check_citation  # noqa: E402


def choose_workspace(connection: sqlite3.Connection) -> Workspace | None:
    with st.sidebar:
        st.header("Workspace")
        with st.form("new_workspace", clear_on_submit=True):
            name = st.text_input("New workspace name")
            if st.form_submit_button("Create workspace"):
                try:
                    st.session_state.workspace = create_workspace(connection, name)
                except ValueError as error:
                    st.error(str(error))

        workspaces = list_workspaces(connection)
        if not workspaces:
            return None
        workspace = st.selectbox(
            "Open workspace", workspaces, format_func=lambda w: w.name, key="workspace"
        )
        with st.popover("Delete workspace"):
            st.write("This deletes its documents and search index. It cannot be undone.")
            if st.button("Delete permanently", type="primary"):
                delete_workspace(connection, workspace.id)
                st.rerun()
        return workspace


def show_sources(connection: sqlite3.Connection, workspace: Workspace, sources: list[Source]):
    with st.form("upload", clear_on_submit=True):
        files = st.file_uploader("Add PDF documents", type="pdf", accept_multiple_files=True)
        submitted = st.form_submit_button("Add to workspace")
    if submitted:
        added = False
        for file in files:
            try:
                index_pdf(connection, workspace.id, file.name, file.getvalue())
                added = True
            except (PdfError, DuplicateSourceError) as error:
                st.error("Could not add this file:")
                st.text(f"{file.name}: {error}")
        if added:
            sources[:] = list_sources(connection, workspace.id)

    if not sources:
        st.info("No documents yet. Add a PDF to begin.")
        return

    source = st.selectbox("Read a document", sources, format_func=lambda s: s.name, key="read")
    pages = get_pages(connection, source.id)
    st.caption(
        f"{len(pages)} pages · added {source.uploaded_at} · version {source.content_hash[:12]}"
    )
    empty = [str(number) for number, text in pages.items() if not text]
    if empty:
        st.warning(
            f"No text could be read on page {', '.join(empty)}. Proofline cannot search or cite "
            "anything there, so missing evidence may be on those pages."
        )
    number = st.number_input("Page", 1, len(pages), key=f"read_page_{source.id}")
    with st.container(border=True):
        st.text(pages[number] or "(no text on this page)")
    if st.button("Delete this document"):
        delete_source(connection, workspace.id, source.id)
        st.rerun()


def show_search(connection: sqlite3.Connection, workspace: Workspace):
    question = st.text_input("What are you looking for?", key="question")
    if not question.strip():
        return
    result = search(connection, workspace.id, question)
    if result.missing_terms:
        st.warning(f"Not found anywhere in this workspace: {', '.join(result.missing_terms)}")
    if not result.hits:
        st.info("No matching passages. That means nothing was found, not that the answer is no.")
        return
    st.caption(
        "Passages ranked by matching words. A match is a place to look, not yet proof of anything."
    )
    for hit in result.hits:
        with st.container(border=True):
            st.text(
                f"{hit.source_name} · Page {hit.page_number} · "
                f"{line_range(hit.start_line, hit.end_line)}\n"
                f"Matched: {', '.join(hit.matched_terms)}"
            )
            st.text(hit.text)


def show_citation_check(
    connection: sqlite3.Connection, workspace: Workspace, sources: list[Source]
):
    if not sources:
        st.info("Add a document first.")
        return
    with st.form("citation"):
        source = st.selectbox("Document", sources, format_func=lambda s: s.name, key="cite")
        page_number = st.number_input("Page", min_value=1, key="cite_page")
        quote = st.text_area("Exact quote", key="cite_quote")
        submitted = st.form_submit_button("Check citation")
    if not submitted:
        return
    citation = Citation(source.id, source.content_hash, page_number, quote)
    result = check_citation(connection, workspace.id, citation)
    if result.passed:
        st.success(f"{result.reason} {line_range(result.start_line, result.end_line)}.")
        st.caption("The quote is real. Whether it supports a claim is still for you to judge.")
    else:
        st.error(f"Citation rejected. {result.reason}")


def line_range(start: int, end: int) -> str:
    return f"Line {start}" if start == end else f"Lines {start}–{end}"


def main():
    st.set_page_config(page_title="Proofline", page_icon="🔎")
    st.title("Proofline")
    st.caption("Evidence before answers.")
    with connect() as connection:
        workspace = choose_workspace(connection)
        if workspace is None:
            st.info("Create a workspace in the sidebar to begin.")
            return
        sources = list_sources(connection, workspace.id)
        sources_tab, search_tab, citation_tab = st.tabs(["Sources", "Search", "Check a citation"])
        with sources_tab:
            show_sources(connection, workspace, sources)
        with search_tab:
            show_search(connection, workspace)
        with citation_tab:
            show_citation_check(connection, workspace, sources)


main()
