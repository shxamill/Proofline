"""Proofline's screen. Start it together with the backend: python -m app

Text from documents and from the AI is untrusted. It is only shown with st.text, st.code or
in tables, never as Markdown, so it cannot add links or images to the page.
"""

import sys
from pathlib import Path

import streamlit as st

# Streamlit puts app/ on the import path, not the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import evaluation_view, research_view, sources_view  # noqa: E402
from app.client import ApiError, call  # noqa: E402


def choose_workspace() -> dict | None:
    with st.sidebar:
        st.header("Workspace")
        with st.form("new_workspace", clear_on_submit=True):
            name = st.text_input("New workspace name", max_chars=100)
            if st.form_submit_button("Create workspace"):
                try:
                    st.session_state.workspace = call("POST", "/workspaces", json={"name": name})
                except ApiError as error:
                    st.error(str(error))

        workspaces = call("GET", "/workspaces")
        if not workspaces:
            return None
        workspace = st.selectbox(
            "Open workspace", workspaces, format_func=lambda w: w["name"], key="workspace"
        )
        with st.popover("Delete workspace"):
            st.write("This deletes its sources and investigations. It cannot be undone.")
            if st.button("Delete permanently", type="primary"):
                call("DELETE", f"/workspaces/{workspace['id']}")
                st.rerun()
        return workspace


def main():
    st.set_page_config(page_title="Proofline", page_icon="🔎", layout="wide")
    st.title("Proofline")
    st.caption("Evidence before answers.")
    try:
        workspace = choose_workspace()
        if workspace is None:
            st.info("Create a workspace in the sidebar to begin.")
            return
        path = f"/workspaces/{workspace['id']}"
        sources = call("GET", f"{path}/sources")
        names = ["Ask", "Overview", "Sources", "Search", "Check a citation", "Evaluation"]
        ask, overview, sources_tab, search, citation, evaluation = st.tabs(names)
        with ask:
            research_view.show(path, sources)
        with overview:
            research_view.show_history(path, sources)
        with sources_tab:
            sources_view.show_sources(path, sources)
        with search:
            sources_view.show_search(path)
        with citation:
            sources_view.show_citation_check(path, sources)
        with evaluation:
            evaluation_view.show()
    except ApiError as error:
        st.error(str(error))


main()
