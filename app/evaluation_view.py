"""Show saved evaluation reports."""

import streamlit as st

from app.client import call


def show() -> None:
    reports = call("GET", "/evaluations")
    if not reports:
        st.info("No evaluation has been run yet. See docs/evaluation.md.")
    for report in reports:
        st.subheader(report["title"])
        st.caption(f"Run on {report['created_at']}. {report['about']}")
        st.dataframe(report["summary"], hide_index=True, width="stretch")
        failures = [case for case in report["cases"] if not case["passed"]]
        with st.expander(f"Failures ({len(failures)} of {len(report['cases'])})"):
            columns = ("config", "id", "category", "question", "problem")
            st.dataframe(
                [{column: case.get(column, "") for column in columns} for case in failures],
                hide_index=True,
                width="stretch",
            )
