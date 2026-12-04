"""Talks to the real databases. Run with: ./dev.ps1 up  then  ./dev.ps1 test-all"""

import pytest

from org_intel.config.settings import Settings
from org_intel.stores.health import default_checks

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("index", [0, 1, 2], ids=["milvus", "postgres", "neo4j"])
def test_database_is_reachable(index: int) -> None:
    check = default_checks(Settings())[index]

    result = check.check()

    assert result.ok, f"{check.name}: {result.detail}"
