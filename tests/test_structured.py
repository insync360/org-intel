"""Ingestion-time extraction (M6): type coercion, grounding, the prompt, and summaries. No real LLM."""

from pathlib import Path

import pytest

from org_intel.clients.base import Message
from org_intel.clients.replies import find_json_object
from org_intel.config.client_config import ClientConfig, load_client_config
from org_intel.ingestion.models import Document, Page
from org_intel.ingestion.structured import (
    StructuredExtractor,
    Summarizer,
    build_extract_prompt,
    clean_rows,
    coerce,
    is_grounded,
    squash,
)

ROOT = Path(__file__).resolve().parents[1]

QC_TEXT = """Monthly Quality Report -
October 2026
Machine Part Defect type Count
CNC-07 VB-2207 porosity 14
ASSY-1 HX-4421 gasket misal
ignment
4
Total 37"""


@pytest.fixture
def config() -> ClientConfig:
    return load_client_config(ROOT / "config" / "client.yaml")


class FakeLLM:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompt = ""
        self.options: dict = {}

    def chat(self, messages: list[Message], **options: object) -> str:
        self.prompt, self.options = messages[0].content, options
        return self.reply


def _doc(text: str) -> Document:
    return Document("QC-2026-10.pdf", Path("QC-2026-10.pdf"), "h", [Page(1, text)], "Monthly Quality Report",
                    doc_no="QC-2026-10")


@pytest.mark.parametrize(("value", "column_type", "expected"), [
    ("14", "int", 14), ("5,000", "int", 5000), (14.0, "int", 14), (14.5, "int", None), (True, "int", None),
    ("many", "int", None), ("yes", "bool", True), ("False", "bool", False), ("maybe", "bool", None),
    ("2026-10", "month", "2026-10"), ("October 2026", "month", None), ("2026-13", "month", None),
    ("2027-03-31", "date", "2027-03-31"), ("31.03.2027", "date", None), ("  CNC-07 ", "text", "CNC-07"),
    ("", "text", None), (None, "int", None),
])
def test_coerce(value, column_type, expected) -> None:
    assert coerce(value, column_type) == expected


def test_grounding_survives_words_split_across_lines() -> None:
    doc = squash(QC_TEXT)
    assert is_grounded("gasket misalignment", "text", doc)  # "gasket misal\nignment" in the PDF text
    assert is_grounded("2026-10", "month", doc)  # written as "October 2026"
    assert not is_grounded("WELD-05", "text", doc)
    assert not is_grounded("2026-12", "month", doc)
    assert is_grounded(False, "bool", doc)  # yes/no is a judgement, not a copied value


def test_clean_rows_drops_invented_and_invalid_values(config: ClientConfig) -> None:
    cfg = config.doc_types["qc_report"].structured
    raw = [
        {"period": "2026-10", "machine": "CNC-07", "part": "VB-2207", "defect_type": "porosity", "defect_count": "14"},
        {"period": "2026-10", "machine": "WELD-05", "part": "HX-4421", "defect_type": "crack", "defect_count": 3},
        {"period": "2026-10", "machine": "ASSY-1", "part": "HX-4421", "defect_type": "gasket misalignment",
         "defect_count": "four"},
        "not a row",
    ]
    rows, dropped = clean_rows(raw, cfg, QC_TEXT)

    assert rows[0] == {"period": "2026-10", "machine": "CNC-07", "part": "VB-2207", "defect_type": "porosity",
                       "defect_count": 14}
    assert rows[1]["machine"] is None and rows[1]["defect_type"] is None  # invented: not in the document
    assert rows[2]["defect_count"] is None
    assert len(rows) == 3
    assert any("WELD-05" in d for d in dropped) and any("'four' is not a valid int" in d for d in dropped)
    assert any("not an object" in d for d in dropped)


def test_one_row_table_keeps_only_the_first_row(config: ClientConfig) -> None:
    cfg = config.doc_types["contract"].structured
    text = "Supply Agreement - Nordseal GmbH. Payment is due 60 days after invoice."
    rows, dropped = clean_rows([{"supplier": "Nordseal GmbH"}, {"supplier": "Nordseal GmbH"}], cfg, text)
    assert len(rows) == 1 and "extra rows" in dropped[0]


def test_extract_prompt_lists_columns_and_rows_rule(config: ClientConfig) -> None:
    prompt = build_extract_prompt(config.doc_types["contract"].structured, "CTR-1.pdf", "TEXT")
    assert "Table \"contracts\"" in prompt
    assert "- has_warranty_clause (bool):" in prompt
    assert "exactly one row" in prompt and prompt.rstrip().endswith("TEXT")


def test_extractor_parses_reply_and_cleans(config: ClientConfig) -> None:
    llm = FakeLLM('<think>hmm</think>```json\n{"rows": [{"period": "2026-10", "machine": "CNC-07", '
                  '"part": "VB-2207", "defect_type": "porosity", "defect_count": 14}]}\n```')
    result = StructuredExtractor(llm, config.enrichment).extract(_doc(QC_TEXT), config.doc_types["qc_report"].structured)
    assert result.table == "defects" and result.rows[0]["defect_count"] == 14 and result.dropped == []
    assert llm.options == {"temperature": 0, "max_tokens": config.enrichment.extraction_max_tokens}


def test_extractor_unreadable_reply_gives_no_rows(config: ClientConfig) -> None:
    result = StructuredExtractor(FakeLLM("Sorry, I can't."), config.enrichment).extract(
        _doc(QC_TEXT), config.doc_types["qc_report"].structured)
    assert result.rows == [] and "unreadable" in result.dropped[0]


def test_summarizer_strips_thinking_and_newlines(config: ClientConfig) -> None:
    llm = FakeLLM("<think>plan</think>Monthly report for October 2026.\nCNC-07 had 14 porosity defects.")
    summary = Summarizer(llm, config.enrichment).summarise(_doc(QC_TEXT))
    assert summary == "Monthly report for October 2026. CNC-07 had 14 porosity defects."
    assert "QC-2026-10" in llm.prompt and "CNC-07 VB-2207 porosity 14" in llm.prompt


def test_find_json_object() -> None:
    assert find_json_object('text {"a": 1} more') == {"a": 1}
    assert find_json_object('```json\n{"rows": []}\n```') == {"rows": []}
    assert find_json_object("[1, 2]") is None and find_json_object("") is None


def test_extractor_retries_once_with_more_room(config: ClientConfig) -> None:
    """M8: hidden reasoning used the whole budget (empty reply): one retry, with the retry options (reasoning off)."""
    class TwoReplies:
        def __init__(self) -> None:
            self.budgets: list[object] = []

        def chat(self, messages, **options):
            self.budgets.append((options["max_tokens"], options.get("chat_template_kwargs")))
            if len(self.budgets) == 1:
                return ""
            return ('{"rows": [{"period": "2026-10", "machine": "CNC-07", "part": "VB-2207", '
                    '"defect_type": "porosity", "defect_count": 14}]}')

    llm = TwoReplies()
    result = StructuredExtractor(llm, config.enrichment).extract(_doc(QC_TEXT), config.doc_types["qc_report"].structured)
    assert len(result.rows) == 1 and result.dropped == []
    assert llm.budgets == [(config.enrichment.extraction_max_tokens, None),
                           (config.enrichment.extraction_retry_max_tokens, {"enable_thinking": False})]


def test_extractor_does_not_retry_a_good_reply(config: ClientConfig) -> None:
    llm = FakeLLM('{"rows": []}')
    StructuredExtractor(llm, config.enrichment).extract(_doc(QC_TEXT), config.doc_types["qc_report"].structured)
    assert llm.options["max_tokens"] == config.enrichment.extraction_max_tokens
