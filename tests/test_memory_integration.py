"""M8: a real follow-up through the real pipeline (needs up, db-setup, ingest and the NVIDIA key; cached after
the first run). This is the milestone's "done when": "When does the Lakeside one end?" is answered correctly."""

import pytest

from org_intel.query.rewriter import Turn

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def app():
    from org_intel.query.factory import build_query_app
    try:
        query_app = build_query_app()
    except Exception as exc:  # missing key, databases down, nothing ingested
        pytest.skip(f"query app not available: {type(exc).__name__}: {exc}")
    yield query_app
    query_app.store.close()


def test_lakeside_follow_up(app) -> None:
    history = [Turn("Which supplier contracts expire in 2027?",
                    "All eight, including Lakeside Fasteners Inc. (2027-01-31) and Nordseal GmbH (2027-03-31).")]
    a = app.pipeline.ask("When does the Lakeside one end?", "confidential", history)
    assert "Lakeside" in (a.rewritten_question or "")
    assert a.found and ("2027-01-31" in a.answer or "January 31, 2027" in a.answer), a.answer


def test_new_chat_makes_no_rewrite(app) -> None:
    a = app.pipeline.ask("What is the tie-bolt torque for HX-4421?", "internal")
    assert a.rewritten_question is None and "52" in a.answer
