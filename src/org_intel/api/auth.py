"""M12: who is calling, and what they may see. Every protected endpoint depends on `current_caller`.

Two kinds of caller:
- a person signed in through POST /auth/login (a cookie): their role in config decides their access level;
- a script with the X-API-Key header (eval, ./dev.ps1 ask): a system caller with the top level.
The page can ask to *view as* a lower level (admins only, for demos); it can never raise its own level.
"""

from dataclasses import dataclass
from functools import lru_cache

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
import secrets

from org_intel.accounts.models import User, UsernameTakenError
from org_intel.accounts.service import AccountError, Accounts, FirstUser, LoginRefused
from org_intel.config.client_config import ClientConfig, UiRole, load_client_config
from org_intel.config.settings import Settings, get_settings
from org_intel.query.retriever import allowed_levels

SYSTEM_ROLE = "System (API key)"


@lru_cache
def get_config() -> ClientConfig:
    return load_client_config(get_settings().client_config_path)


@lru_cache
def get_accounts() -> Accounts:
    """Users in Postgres. On first start (no users yet) the LOGIN_* names and hashes from .env become users."""
    from org_intel.accounts.stores import PostgresAccountStore
    from org_intel.stores.postgres_store import postgres_conninfo

    settings, config = get_settings(), get_config()
    accounts = Accounts(PostgresAccountStore(postgres_conninfo(settings)), config.accounts, config.ui.roles)
    secret = lambda s: s.get_secret_value() if s else None  # noqa: E731
    accounts.seed([
        FirstUser(settings.login_owner_user, secret(settings.login_owner_hash), config.accounts.owner_role),
        FirstUser(settings.login_tester_user, secret(settings.login_tester_hash), config.accounts.tester_role),
    ])
    return accounts


@dataclass(frozen=True)
class Caller:
    user: User | None  # None: a script using the API key
    role: UiRole

    @property
    def admin(self) -> bool:
        return self.role.admin

    @property
    def level(self) -> str:
        return self.role.access_level

    def view_level(self, requested: str | None, config: ClientConfig) -> str:
        """The level to answer at. Admins may view as a lower level; anyone else always gets their own."""
        if requested and self.admin and requested in allowed_levels(self.level, config.retrieval.access_levels):
            return requested
        return self.level

    def view_levels(self, requested: str | None, config: ClientConfig) -> list[str]:
        return allowed_levels(self.view_level(requested, config), config.retrieval.access_levels)


def current_caller(request: Request, x_api_key: str | None = Header(default=None),
                   settings: Settings = Depends(get_settings), config: ClientConfig = Depends(get_config),
                   accounts: Accounts = Depends(get_accounts)) -> Caller:
    token = request.cookies.get(config.accounts.cookie_name)
    if token:
        user = accounts.user_for(token)
        role = accounts.role_of(user) if user else None
        if user and role:
            return Caller(user, role)
    expected = settings.api_key.get_secret_value() if settings.api_key else ""
    if x_api_key and expected and secrets.compare_digest(x_api_key, expected):
        top = config.retrieval.access_levels[-1]
        return Caller(None, UiRole(label=SYSTEM_ROLE, access_level=top, admin=True))
    raise HTTPException(401, "Please sign in")


def require_admin(caller: Caller = Depends(current_caller)) -> Caller:
    if not caller.admin:
        raise HTTPException(403, "Only an administrator can do this")
    return caller


def client_address(request: Request) -> str:
    """The browser's address: Caddy (and the Vite dev server) put it first in X-Forwarded-For."""
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


# --- /auth: sign in, sign out, who am I ------------------------------------------------------------------

router = APIRouter(prefix="/auth")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class PasswordChange(BaseModel):
    current: str = Field(min_length=1, max_length=200)
    new: str = Field(min_length=1, max_length=200)


def me(caller: Caller, config: ClientConfig) -> dict:
    user = caller.user
    return {
        "username": user.username if user else "system",
        "display_name": user.display_name if user else SYSTEM_ROLE,
        "role": caller.role.label,
        "access_level": caller.level,
        "admin": caller.admin,
        "view_levels": allowed_levels(caller.level, config.retrieval.access_levels),  # what "View as" may pick
    }


@router.get("/info")
def info(config: ClientConfig = Depends(get_config)) -> dict:
    """What the sign-in page shows before anyone is signed in: the brand only, nothing about the documents."""
    return {"brand": config.ui.brand, "site": config.ui.site, "min_password_chars": config.accounts.min_password_chars}


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, settings: Settings = Depends(get_settings),
          config: ClientConfig = Depends(get_config), accounts: Accounts = Depends(get_accounts)) -> dict:
    try:
        token, user = accounts.login(body.username.strip(), body.password, client_address(request))
    except LoginRefused as exc:
        headers = {"Retry-After": str(exc.retry_after_s)} if exc.retry_after_s else None
        raise HTTPException(429 if exc.retry_after_s else 401, str(exc), headers=headers) from exc
    response.set_cookie(config.accounts.cookie_name, token, max_age=int(config.accounts.session_days * 86400),
                        httponly=True, samesite="lax", secure=settings.session_cookie_secure, path="/")
    role = accounts.role_of(user)
    assert role is not None  # login() refuses users whose role is not in config
    return me(Caller(user, role), config)


@router.post("/logout")
def logout(request: Request, response: Response, config: ClientConfig = Depends(get_config),
           accounts: Accounts = Depends(get_accounts)) -> dict:
    accounts.logout(request.cookies.get(config.accounts.cookie_name))
    response.delete_cookie(config.accounts.cookie_name, path="/")
    return {"signed_out": True}


@router.get("/me")
def who_am_i(caller: Caller = Depends(current_caller), config: ClientConfig = Depends(get_config)) -> dict:
    return me(caller, config)


@router.get("/check")
def check(caller: Caller = Depends(require_admin)) -> dict:
    """For Caddy's forward_auth in front of /classic: 200 for an administrator, 401/403 otherwise.
    Admins only: the Streamlit page calls the API with the server's API key and lets you pick any level, so letting
    other roles in would let them see above their own level."""
    return {"ok": True}


@router.post("/password")
def change_password(body: PasswordChange, response: Response, caller: Caller = Depends(current_caller),
                    config: ClientConfig = Depends(get_config), accounts: Accounts = Depends(get_accounts)) -> dict:
    if caller.user is None:
        raise HTTPException(400, "The API key has no password to change")
    try:
        accounts.change_password(caller.user, body.current, body.new)
    except AccountError as exc:
        raise HTTPException(422, str(exc)) from exc
    response.delete_cookie(config.accounts.cookie_name, path="/")  # every session ended: sign in again
    return {"changed": True}


# --- /admin/users: people (administrators only) ------------------------------------------------------------

admin_router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class NewUser(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    display_name: str = Field(default="", max_length=80)
    role: str
    password: str = Field(min_length=1, max_length=200)


class UserChange(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    role: str | None = None
    disabled: bool | None = None
    password: str | None = Field(default=None, max_length=200)


@admin_router.get("/users")
def list_users(accounts: Accounts = Depends(get_accounts), config: ClientConfig = Depends(get_config)) -> dict:
    return {"users": [u.to_dict() for u in accounts.list_users()], "roles": [r.model_dump() for r in config.ui.roles]}


@admin_router.post("/users", status_code=201)
def add_user(body: NewUser, accounts: Accounts = Depends(get_accounts)) -> dict:
    try:
        return accounts.add_user(body.username.strip(), body.display_name, body.role, body.password).to_dict()
    except UsernameTakenError as exc:
        raise HTTPException(409, f"The username '{body.username}' is taken") from exc
    except AccountError as exc:
        raise HTTPException(422, str(exc)) from exc


@admin_router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserChange, caller: Caller = Depends(current_caller),
                accounts: Accounts = Depends(get_accounts)) -> dict:
    try:
        return accounts.update_user(caller.user, user_id, body.display_name, body.role, body.disabled,
                                    body.password).to_dict()
    except AccountError as exc:
        raise HTTPException(404 if "No such" in str(exc) else 422, str(exc)) from exc
