from pathlib import Path

import pytest

from org_intel.config.client_config import ClientConfig, ClientConfigError, load_client_config

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["client.yaml", "client.example.yaml"])
def test_real_config_files_load(name: str) -> None:
    cfg = load_client_config(ROOT / "config" / name)

    assert cfg.doc_types["sop"].match == "SOP-*"
    assert cfg.doc_types["sop"].chunker == "by_heading"
    assert cfg.retrieval.top_n <= cfg.retrieval.top_k


def test_typo_gives_clear_error(tmp_path: Path) -> None:
    bad = tmp_path / "client.yaml"
    bad.write_text(
        "client: x\ndepartment_default: q\nmetadata: []\ndoc_types: {}\n"
        "retrieval: {top_k: 20, top_nn: 5, decline_threshold: 0}\n",
        encoding="utf-8",
    )
    with pytest.raises(ClientConfigError, match="top_nn"):
        load_client_config(bad)


def test_missing_file_gives_clear_error(tmp_path: Path) -> None:
    with pytest.raises(ClientConfigError, match="not found"):
        load_client_config(tmp_path / "nope.yaml")


@pytest.mark.parametrize("name", ["client.yaml", "client.example.yaml"])
def test_ui_section_loads(name: str) -> None:
    ui = load_client_config(ROOT / "config" / name).ui
    assert ui.request_timeout_s > 0
    assert ui.example_questions, "the demo page needs example questions"


def test_ui_timeout_must_be_positive(tmp_path: Path) -> None:
    text = (ROOT / "config" / "client.yaml").read_text(encoding="utf-8")
    bad = tmp_path / "bad.yaml"
    bad.write_text(text.replace("request_timeout_s: 120", "request_timeout_s: 0"), encoding="utf-8")
    with pytest.raises(ClientConfigError, match="request_timeout_s"):
        load_client_config(bad)


def test_components_table_is_not_routable() -> None:
    """M8: the graph's components table is stored but not offered to the SQL router."""
    from org_intel.stores.postgres_store import PostgresStore
    config = load_client_config(ROOT / "config" / "client.yaml")
    store = PostgresStore("host=unused", "kb", "kb_reader", config)
    assert set(store.tables()) == {"defects", "contracts"}
    assert set(store.all_tables()) == {"defects", "contracts", "components"}


def test_graph_columns_must_exist() -> None:
    import yaml
    raw = yaml.safe_load((ROOT / "config" / "client.yaml").read_text(encoding="utf-8"))
    raw["graph"]["defects"]["machine"] = "machine_id"
    with pytest.raises(ValueError, match="machine_id"):
        ClientConfig.model_validate(raw)


def test_ui_role_must_use_a_known_access_level() -> None:
    import yaml
    raw = yaml.safe_load((ROOT / "config" / "client.yaml").read_text(encoding="utf-8"))
    raw["ui"]["roles"][0]["access_level"] = "secret"
    with pytest.raises(ValueError, match="secret"):
        ClientConfig.model_validate(raw)
    raw = yaml.safe_load((ROOT / "config" / "client.yaml").read_text(encoding="utf-8"))
    raw["ui"]["default_role"] = "Nobody"
    with pytest.raises(ValueError, match="Nobody"):
        ClientConfig.model_validate(raw)
