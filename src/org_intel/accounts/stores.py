"""Two AccountStores: Postgres (the app) and a dictionary (tests). Usernames are stored in lower case."""

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

from org_intel.accounts.models import User, UsernameTakenError
from org_intel.stores.app_schema import APP_SCHEMA, ensure_app_schema

_CHANGEABLE = ("display_name", "role", "disabled", "password_hash")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MemoryAccountStore:
    def __init__(self) -> None:
        self._users: dict[int, tuple[User, str]] = {}
        self._sessions: dict[str, tuple[int, datetime]] = {}

    def ensure_schema(self) -> None:
        pass

    def count_users(self) -> int:
        return len(self._users)

    def add_user(self, username: str, display_name: str, password_hash: str, role: str) -> User:
        if self.find_user(username):
            raise UsernameTakenError(username)
        user = User(len(self._users) + 1, username.lower(), display_name, role, False, _now())
        self._users[user.id] = (user, password_hash)
        return user

    def find_user(self, username: str) -> tuple[User, str] | None:
        return next((u for u in self._users.values() if u[0].username == username.lower()), None)

    def get_user(self, user_id: int) -> tuple[User, str] | None:
        return self._users.get(user_id)

    def list_users(self) -> list[User]:
        return [u for u, _ in self._users.values()]

    def update_user(self, user_id: int, **changes: Any) -> User | None:
        found = self._users.get(user_id)
        if not found:
            return None
        user, hashed = found
        hashed = changes.pop("password_hash", None) or hashed
        user = replace(user, **{k: v for k, v in changes.items() if k in _CHANGEABLE and v is not None})
        self._users[user_id] = (user, hashed)
        return user

    def create_session(self, token_hash: str, user_id: int, expires_at: datetime) -> None:
        self._sessions[token_hash] = (user_id, expires_at)

    def session_user(self, token_hash: str, now: datetime) -> User | None:
        found = self._sessions.get(token_hash)
        if not found or found[1] <= now:
            return None
        return self._users[found[0]][0]

    def delete_session(self, token_hash: str) -> None:
        self._sessions.pop(token_hash, None)

    def delete_sessions_of(self, user_id: int) -> None:
        self._sessions = {k: v for k, v in self._sessions.items() if v[0] != user_id}


_USER_COLUMNS = "id, username, display_name, role, disabled, created_at"


def _user(row: dict[str, Any]) -> User:
    return User(row["id"], row["username"], row["display_name"], row["role"], row["disabled"], row["created_at"])


class PostgresAccountStore:
    """Users and sessions in schema `app`, as the app role. Never returns or logs a password, only its hash."""

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self._conninfo, row_factory=dict_row)

    def ensure_schema(self) -> None:
        ensure_app_schema(self._conninfo)

    def count_users(self) -> int:
        with self._connect() as conn:
            return conn.execute(f"SELECT count(*) AS n FROM {APP_SCHEMA}.users").fetchone()["n"]

    def add_user(self, username: str, display_name: str, password_hash: str, role: str) -> User:
        try:
            with self._connect() as conn:
                row = conn.execute(
                    f"INSERT INTO {APP_SCHEMA}.users (username, display_name, password_hash, role) "
                    f"VALUES (%s, %s, %s, %s) RETURNING {_USER_COLUMNS}",
                    (username.lower(), display_name, password_hash, role)).fetchone()
        except psycopg.errors.UniqueViolation as exc:
            raise UsernameTakenError(username) from exc
        return _user(row)

    def _one(self, where: str, value: Any) -> tuple[User, str] | None:
        with self._connect() as conn:
            row = conn.execute(f"SELECT {_USER_COLUMNS}, password_hash FROM {APP_SCHEMA}.users WHERE {where} = %s",
                               (value,)).fetchone()
        return (_user(row), row["password_hash"]) if row else None

    def find_user(self, username: str) -> tuple[User, str] | None:
        return self._one("username", username.lower())

    def get_user(self, user_id: int) -> tuple[User, str] | None:
        return self._one("id", user_id)

    def list_users(self) -> list[User]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT {_USER_COLUMNS} FROM {APP_SCHEMA}.users ORDER BY username").fetchall()
        return [_user(r) for r in rows]

    def update_user(self, user_id: int, **changes: Any) -> User | None:
        sets = {k: v for k, v in changes.items() if k in _CHANGEABLE and v is not None}
        if not sets:
            found = self.get_user(user_id)
            return found[0] if found else None
        assignments = ", ".join(f"{k} = %s" for k in sets)  # keys come from _CHANGEABLE only, never from input
        with self._connect() as conn:
            row = conn.execute(f"UPDATE {APP_SCHEMA}.users SET {assignments} WHERE id = %s RETURNING {_USER_COLUMNS}",
                               (*sets.values(), user_id)).fetchone()
        return _user(row) if row else None

    def create_session(self, token_hash: str, user_id: int, expires_at: datetime) -> None:
        with self._connect() as conn:
            conn.execute(f"DELETE FROM {APP_SCHEMA}.sessions WHERE expires_at < now()")  # tidy as we go
            conn.execute(f"INSERT INTO {APP_SCHEMA}.sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                         (token_hash, user_id, expires_at))

    def session_user(self, token_hash: str, now: datetime) -> User | None:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT u.id, u.username, u.display_name, u.role, u.disabled, u.created_at "
                f"FROM {APP_SCHEMA}.sessions s JOIN {APP_SCHEMA}.users u ON u.id = s.user_id "
                f"WHERE s.token_hash = %s AND s.expires_at > %s", (token_hash, now)).fetchone()
        return _user(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        with self._connect() as conn:
            conn.execute(f"DELETE FROM {APP_SCHEMA}.sessions WHERE token_hash = %s", (token_hash,))

    def delete_sessions_of(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute(f"DELETE FROM {APP_SCHEMA}.sessions WHERE user_id = %s", (user_id,))
