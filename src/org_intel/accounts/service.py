"""M12: signing in and out, and managing people. The API calls this; the store underneath is swappable.

A login gives the browser a random token in an HttpOnly cookie. Only its SHA-256 is stored, so a copy of the
database can't be used to sign in. Signing out deletes the session row: the cookie stops working at once.
Wrong passwords are counted per username and per address; too many and that one waits (LoginLimiter).
"""

import hashlib
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from org_intel.accounts.models import AccountStore, User
from org_intel.accounts.passwords import hash_password, looks_like_bcrypt, verify_password
from org_intel.config.client_config import AccountsConfig, UiRole

USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,39}$")


class LoginRefused(Exception):
    def __init__(self, message: str, retry_after_s: int = 0) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class AccountError(ValueError):
    """A request to change people that can't be done (bad role, short password, unknown user)."""


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class LoginLimiter:
    """Counts wrong passwords per key ('user:ana', 'ip:1.2.3.4'). At max_failed, the key waits lockout_s."""

    def __init__(self, max_failed: int, lockout_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._max, self._lockout, self._clock = max_failed, lockout_s, clock
        self._failed: dict[str, int] = {}
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait_s(self, keys: list[str]) -> int:
        """Seconds until these keys may try again (0 = now)."""
        now = self._clock()
        with self._lock:
            return max([0] + [int(self._until[k] - now) + 1 for k in keys if self._until.get(k, 0) > now])

    def failed(self, keys: list[str]) -> None:
        with self._lock:
            for k in keys:
                self._failed[k] = self._failed.get(k, 0) + 1
                if self._failed[k] >= self._max:
                    self._until[k] = self._clock() + self._lockout
                    self._failed[k] = 0

    def succeeded(self, keys: list[str]) -> None:
        with self._lock:
            for k in keys:
                self._failed.pop(k, None)


@dataclass(frozen=True)
class FirstUser:
    username: str | None
    password_hash: str | None
    role: str


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Accounts:
    def __init__(self, store: AccountStore, config: AccountsConfig, roles: list[UiRole],
                 limiter: LoginLimiter | None = None, clock: Callable[[], datetime] = _utcnow) -> None:
        self._store, self._config, self._clock = store, config, clock
        self._roles = {r.label: r for r in roles}
        self._limiter = limiter or LoginLimiter(config.max_failed_logins, config.lockout_minutes * 60)

    # ---------- start-up ----------

    def seed(self, first: list[FirstUser]) -> list[str]:
        """An empty users table gets the first users (from .env). Returns the usernames made."""
        self._store.ensure_schema()
        if self._store.count_users():
            return []
        made = []
        for f in first:
            if f.username and looks_like_bcrypt(f.password_hash) and USERNAME.match(f.username.lower()):
                self._store.add_user(f.username, f.username.capitalize(), f.password_hash or "", f.role)
                made.append(f.username.lower())
        return made

    def role_of(self, user: User) -> UiRole | None:
        return self._roles.get(user.role)

    # ---------- sign in / out ----------

    def login(self, username: str, password: str, address: str) -> tuple[str, User]:
        """A new session token for these credentials, or LoginRefused (the same words for every wrong case)."""
        keys = [f"user:{username.lower()}", f"ip:{address}"]
        wait = self._limiter.wait_s(keys)
        if wait:
            raise LoginRefused(f"Too many wrong attempts. Try again in {max(1, round(wait / 60))} min.", wait)
        found = self._store.find_user(username)
        ok = verify_password(password, found[1] if found else None)  # runs bcrypt even for unknown names
        if not found or not ok or found[0].disabled or found[0].role not in self._roles:
            self._limiter.failed(keys)
            raise LoginRefused("Wrong username or password.")
        self._limiter.succeeded(keys)
        token = secrets.token_urlsafe(32)
        expires = self._clock() + timedelta(days=self._config.session_days)
        self._store.create_session(token_hash(token), found[0].id, expires)
        return token, found[0]

    def user_for(self, token: str | None) -> User | None:
        if not token:
            return None
        user = self._store.session_user(token_hash(token), self._clock())
        return user if user and not user.disabled else None

    def logout(self, token: str | None) -> None:
        if token:
            self._store.delete_session(token_hash(token))

    def change_password(self, user: User, old: str, new: str) -> None:
        found = self._store.get_user(user.id)
        if not found or not verify_password(old, found[1]):
            raise AccountError("The current password is wrong.")
        self._check_password(new)
        self._store.update_user(user.id, password_hash=hash_password(new))
        self._store.delete_sessions_of(user.id)  # every other browser signs in again

    # ---------- admin ----------

    def list_users(self) -> list[User]:
        return self._store.list_users()

    def add_user(self, username: str, display_name: str, role: str, password: str) -> User:
        if not USERNAME.match(username.lower()):
            raise AccountError("Username: 2-40 characters, letters, digits, dot, dash or underscore.")
        self._check_role(role)
        self._check_password(password)
        return self._store.add_user(username, display_name.strip() or username, hash_password(password), role)

    def update_user(self, actor: User | None, user_id: int, display_name: str | None = None, role: str | None = None,
                    disabled: bool | None = None, password: str | None = None) -> User:
        if role is not None:
            self._check_role(role)
        if actor and actor.id == user_id and (disabled or (role is not None and not self._roles[role].admin)):
            raise AccountError("You can't disable yourself or remove your own admin role.")
        hashed = None
        if password is not None:
            self._check_password(password)
            hashed = hash_password(password)
        user = self._store.update_user(user_id, display_name=display_name, role=role, disabled=disabled,
                                       password_hash=hashed)
        if user is None:
            raise AccountError("No such user.")
        if disabled or hashed or role is not None:
            self._store.delete_sessions_of(user_id)  # the change applies from their next sign-in
        return user

    def _check_role(self, role: str) -> None:
        if role not in self._roles:
            raise AccountError(f"Unknown role '{role}'. Roles: {', '.join(self._roles)}.")

    def _check_password(self, password: str) -> None:
        if len(password) < self._config.min_password_chars:
            raise AccountError(f"Passwords need at least {self._config.min_password_chars} characters.")
        if len(password.encode("utf-8")) > 72:
            raise AccountError("Passwords can be at most 72 bytes long.")  # bcrypt's limit
