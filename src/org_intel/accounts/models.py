"""M12: people and their logins. The store is an interface, so tests use a dictionary and the app uses Postgres."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class User:
    id: int
    username: str
    display_name: str
    role: str  # one of config ui.roles (label)
    disabled: bool
    created_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "username": self.username, "display_name": self.display_name, "role": self.role,
                "disabled": self.disabled, "created_at": self.created_at.isoformat()}


class AccountStore(Protocol):
    def ensure_schema(self) -> None: ...
    def count_users(self) -> int: ...
    def add_user(self, username: str, display_name: str, password_hash: str, role: str) -> User: ...
    def find_user(self, username: str) -> tuple[User, str] | None: ...  # (user, password hash)
    def get_user(self, user_id: int) -> tuple[User, str] | None: ...
    def list_users(self) -> list[User]: ...
    def update_user(self, user_id: int, **changes: Any) -> User | None: ...  # display_name, role, disabled, password_hash
    def create_session(self, token_hash: str, user_id: int, expires_at: datetime) -> None: ...
    def session_user(self, token_hash: str, now: datetime) -> User | None: ...
    def delete_session(self, token_hash: str) -> None: ...
    def delete_sessions_of(self, user_id: int) -> None: ...


class UsernameTakenError(ValueError):
    """Another account already has this username."""
