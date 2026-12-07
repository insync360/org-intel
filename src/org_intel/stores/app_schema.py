"""M12: the app's own tables (people, logins, chats) in Postgres schema `app`.

Owned by the app role (kb_app). The reader role (kb_reader) gets no grant on this schema, so SQL written by the
LLM (which runs as kb_reader) can never read users, password hashes, sessions or anyone's chats.
"""

import psycopg

APP_SCHEMA = "app"

DDL = [
    f"CREATE SCHEMA IF NOT EXISTS {APP_SCHEMA}",
    f"""CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.users (
        id bigserial PRIMARY KEY,
        username text UNIQUE NOT NULL,
        display_name text NOT NULL,
        password_hash text NOT NULL,
        role text NOT NULL,
        disabled boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL DEFAULT now())""",
    f"""CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.sessions (
        token_hash text PRIMARY KEY,
        user_id bigint NOT NULL REFERENCES {APP_SCHEMA}.users(id) ON DELETE CASCADE,
        expires_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""",
    f"""CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.chats (
        id text PRIMARY KEY,
        user_id bigint NOT NULL REFERENCES {APP_SCHEMA}.users(id) ON DELETE CASCADE,
        title text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now())""",
    f"CREATE INDEX IF NOT EXISTS chats_by_user ON {APP_SCHEMA}.chats (user_id, updated_at DESC)",
    f"""CREATE TABLE IF NOT EXISTS {APP_SCHEMA}.messages (
        id bigserial PRIMARY KEY,
        chat_id text NOT NULL REFERENCES {APP_SCHEMA}.chats(id) ON DELETE CASCADE,
        question text NOT NULL,
        answer jsonb NOT NULL,
        events jsonb NOT NULL,
        access_level text NOT NULL,
        feedback smallint,
        comment text,
        created_at timestamptz NOT NULL DEFAULT now())""",
    f"CREATE INDEX IF NOT EXISTS messages_by_chat ON {APP_SCHEMA}.messages (chat_id, id)",
]


def ensure_app_schema(conninfo: str) -> None:
    """Create the schema and tables if missing (safe to run every time)."""
    with psycopg.connect(conninfo) as conn:
        for statement in DDL:
            conn.execute(statement)
