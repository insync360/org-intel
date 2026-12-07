"""Shared test setup. M12: every API test gets an in-memory accounts store, so no test needs Postgres to sign in."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from org_intel.accounts.passwords import hash_password
from org_intel.accounts.service import Accounts
from org_intel.accounts.stores import MemoryAccountStore
from org_intel.chats.store import MemoryChatStore
from org_intel.config.client_config import load_client_config

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "correct-horse-1"
_HASH = hash_password(PASSWORD)  # once: bcrypt is slow on purpose


def make_accounts() -> Accounts:
    """Three people, one per role in config/client.yaml: quality (internal), buyer (confidential), boss (admin)."""
    config = load_client_config(ROOT / "config" / "client.yaml")
    store = MemoryAccountStore()
    store.add_user("quality", "Quinn", _HASH, "Quality engineer")
    store.add_user("buyer", "Bea", _HASH, "Procurement manager")
    store.add_user("boss", "Bo", _HASH, "Administrator")
    return Accounts(store, config.accounts, config.ui.roles)


@pytest.fixture(autouse=True)
def memory_accounts() -> Iterator[Accounts]:
    from org_intel.api.app import app
    from org_intel.api.auth import get_accounts

    accounts = make_accounts()
    app.dependency_overrides[get_accounts] = lambda: accounts
    yield accounts
    app.dependency_overrides.pop(get_accounts, None)


@pytest.fixture(autouse=True)
def memory_chats() -> Iterator[MemoryChatStore]:
    """Saved chats in a dictionary (M12). User ids match make_accounts(): 1 quality, 2 buyer, 3 boss."""
    from org_intel.api.app import app
    from org_intel.api.chats import get_chat_store

    store = MemoryChatStore({1: "quality", 2: "buyer", 3: "boss"})
    app.dependency_overrides[get_chat_store] = lambda: store
    yield store
    app.dependency_overrides.pop(get_chat_store, None)
