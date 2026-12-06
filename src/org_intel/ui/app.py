"""The demo web page (M7): ask a question, see the answer, its sources and how it was answered.

    ./dev.ps1 run     # terminal 1: the API on http://localhost:8000
    ./dev.ps1 ui      # terminal 2: this page on http://localhost:8501

A thin client: every question goes to POST /ask; logic for what to show lives in `view.py`.
Tests put a fake client in st.session_state["client"] before the page runs.
"""

import time
from typing import Any

import streamlit as st

from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.config.settings import get_ui_settings
from org_intel.ui import view
from org_intel.ui.client import AskClient, HttpAskClient, UiError


@st.cache_resource
def load_config() -> ClientConfig:
    return load_client_config(get_ui_settings().client_config_path)


def get_client(config: ClientConfig) -> AskClient:
    if "client" not in st.session_state:
        settings = get_ui_settings()
        key = settings.api_key.get_secret_value() if settings.api_key else None
        st.session_state.client = HttpAskClient(settings.api_url, key, config.ui.request_timeout_s)
    return st.session_state.client


def md(text: str) -> str:
    """Show text as written: '$' would otherwise start a formula in Streamlit markdown."""
    return text.replace("$", "\\$")


def sidebar(config: ClientConfig, client: AskClient) -> tuple[str, bool]:
    levels = config.retrieval.access_levels
    with st.sidebar:
        level = st.selectbox("Access level (demo: in production this comes from SSO)", levels,
                             index=levels.index(config.retrieval.default_access_level), key="access_level")
        details = st.checkbox("Show how it was answered", value=True, key="show_details")
        if config.ui.example_questions:
            st.markdown("**Try an example**")
            for i, ex in enumerate(config.ui.example_questions):
                if st.button(ex.text, key=f"example_{i}", help=f"Shows: {ex.shows}", use_container_width=True):
                    st.session_state.pending = ex.text
        st.divider()
        if "api_ok" not in st.session_state or st.button("Check API again", key="recheck"):
            st.session_state.api_ok = client.health()
        if st.session_state.api_ok:
            st.success("API connected")
        else:
            st.warning("API not reachable or a database is down. Start it with ./dev.ps1 up and ./dev.ps1 run")
    return level, details


def ask(client: AskClient, question: str, level: str, history_size: int) -> None:
    start = time.perf_counter()
    try:
        with st.spinner("Searching the documents..."):
            answer = client.ask(question, level)
    except UiError as exc:
        st.session_state.error = str(exc)
        return
    st.session_state.error = None
    entry = {"answer": answer, "seconds": round(time.perf_counter() - start, 1), "level": level}
    st.session_state.history = ([entry] + st.session_state.get("history", []))[: history_size + 1]


def show_answer(entry: dict[str, Any], details: bool, compact: bool = False) -> None:
    """compact: inside an expander (earlier questions), where Streamlit allows no nested expanders."""
    answer = entry["answer"]
    declined = view.decline_text(answer)
    if declined:
        st.info(md(declined))
    else:
        st.markdown(md(answer["answer"]))
    st.caption(md(f"Route: {view.route_label(answer)} · {entry['seconds']} s · access level: {entry['level']}"))
    fallback = view.fallback_text(answer)
    if fallback:
        st.caption(md(fallback))

    if answer.get("citations"):
        st.markdown("**Sources**")
        for c in answer["citations"]:
            if compact:
                st.caption(md(view.citation_label(c)))
                continue
            with st.expander(md(view.citation_label(c))):
                st.text(c.get("snippet", ""))

    if details and not compact:
        with st.expander("How it was answered"):
            sql = view.sql_text(answer)
            if sql:
                st.markdown("Query the LLM wrote (run read-only, with row-level security for your access level):")
                st.code(sql, language="sql", wrap_lines=True)
                table = view.sql_table(answer)
                if table and table.rows:
                    st.dataframe([dict(zip(table.columns, r)) for r in table.rows], hide_index=True)
                elif table:
                    st.markdown("_No rows._")
            sources = view.retrieved_sources(answer)
            if sources:
                st.markdown("Passages search ranked highest (rerank score: higher is closer):")
                st.dataframe(sources, hide_index=True)
            if not sql and not sources:
                st.markdown("_No retrieval ran (for example: the question named an unknown code)._")


def main() -> None:
    config = load_config()
    st.set_page_config(page_title=config.ui.title, layout="wide")
    st.title(config.ui.title)
    client = get_client(config)
    level, details = sidebar(config, client)

    with st.form("ask", clear_on_submit=False):
        question = st.text_input("Your question", key="question", placeholder="e.g. What is the tie-bolt torque for HX-4421?")
        submitted = st.form_submit_button("Ask")
    pending = st.session_state.pop("pending", None)
    if pending:
        ask(client, pending, level, config.ui.history_size)
    elif submitted and question.strip():
        ask(client, question.strip(), level, config.ui.history_size)

    if st.session_state.get("error"):
        st.error(md(st.session_state.error))
    history = st.session_state.get("history", [])
    if history:
        st.subheader(md(history[0]["answer"]["question"]))
        show_answer(history[0], details)
    if len(history) > 1:
        st.divider()
        st.markdown("**Earlier questions**")
        for entry in history[1:]:
            with st.expander(md(entry["answer"]["question"])):
                show_answer(entry, details=False, compact=True)


main()
