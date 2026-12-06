"""The Streamlit page, run headless with Streamlit's AppTest and a fake API client (no network)."""

from pathlib import Path
from typing import Any

from streamlit.testing.v1 import AppTest

from org_intel.ui.client import UiError

APP = str(Path(__file__).resolve().parents[1] / "src" / "org_intel" / "ui" / "app.py")

SQL_ANSWER = {
    "question": "Which contracts give less than 24 months of warranty?", "found": True,
    "answer": "Six contracts give less than 24 months [1].", "route": "sql", "declined_reason": None,
    "citations": [{"n": 1, "source": "CTR-2026-003.pdf", "doc_no": "CTR-2026-003", "version": "1", "page": 1,
                   "title": "Contract", "snippet": "supplier=Bharat"}],
    "debug": {"route": "sql", "sql": "SELECT supplier, source AS sources FROM contracts",
              "sql_columns": ["supplier", "sources"], "sql_rows": [["Bharat", "CTR-2026-003.pdf"]]},
}
DECLINED = {"question": "What is the welding current for WELD-05?", "found": False, "answer": "Not found in the documents.",
            "route": "search", "declined_reason": "unknown_id", "citations": [], "debug": {"ids": ["WELD-05"]}}


class FakeClient:
    def __init__(self, reply: dict[str, Any] | None = None, error: str | None = None) -> None:
        self.reply, self.error = reply, error
        self.calls: list[tuple[str, str]] = []

    def ask(self, question: str, access_level: str) -> dict[str, Any]:
        self.calls.append((question, access_level))
        if self.error:
            raise UiError(self.error)
        assert self.reply is not None
        return self.reply

    def health(self) -> bool:
        return True


def run_page(client: FakeClient) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["client"] = client
    at.run()
    assert not at.exception, at.exception
    return at


def ask(at: AppTest, question: str) -> AppTest:
    at.text_input(key="question").input(question)
    next(b for b in at.button if b.label == "Ask").click()
    at.run()
    assert not at.exception, at.exception
    return at


def page_text(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [e.label for e in at.expander]
    parts += [i.value for i in at.info] + [e.value for e in at.error] + [s.value for s in at.subheader]
    return "\n".join(str(p) for p in parts)


def test_page_loads_with_access_levels_and_examples() -> None:
    at = run_page(FakeClient(SQL_ANSWER))
    assert at.title[0].value.startswith("org-intel")
    assert at.selectbox(key="access_level").options == ["public", "internal", "confidential"]
    assert at.selectbox(key="access_level").value == "internal"
    assert any(b.key and b.key.startswith("example_") for b in at.button)
    assert at.success, "API status should show connected"


def test_asking_shows_answer_sources_route_and_sql() -> None:
    client = FakeClient(SQL_ANSWER)
    at = run_page(client)
    at.selectbox(key="access_level").set_value("confidential")
    ask(at, SQL_ANSWER["question"])
    assert client.calls == [(SQL_ANSWER["question"], "confidential")]
    text = page_text(at)
    assert "Six contracts give less than 24 months [1]." in text
    assert "Route: SQL (answered from facts" in text
    assert "[1] CTR-2026-003 Rev 1, page 1" in text
    assert at.code[0].value.startswith("SELECT supplier")
    assert at.dataframe, "the SQL rows should be shown as a table"


def test_decline_shows_info_box_with_reason() -> None:
    at = ask(run_page(FakeClient(DECLINED)), DECLINED["question"])
    assert at.info and "appears in no document" in at.info[0].value


def test_api_error_is_shown_not_raised() -> None:
    at = ask(run_page(FakeClient(error="API not reachable at http://x: start it with ./dev.ps1 run")), "anything?")
    assert at.error and "./dev.ps1 run" in at.error[0].value


def test_example_button_asks_that_question() -> None:
    client = FakeClient(SQL_ANSWER)
    at = run_page(client)
    next(b for b in at.button if b.key == "example_0").click()
    at.run()
    assert client.calls and client.calls[0][0] == at.button(key="example_0").label


def test_earlier_questions_are_kept() -> None:
    at = run_page(FakeClient(SQL_ANSWER))
    ask(at, "first question")
    ask(at, "second question")
    assert "Earlier questions" in page_text(at)
