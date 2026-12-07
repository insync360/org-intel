"""One-time database setup, run as the Postgres admin (M8): the roles the app uses instead of the admin account.

    app role (kb_app)     logs in; NOT a superuser, cannot bypass row-level security, cannot create roles or
                          databases. Owns the fact schema, so ingestion can write. May switch to the reader role.
    reader role (kb_reader)  cannot log in; generated SQL runs as this role, and RLS decides which rows it sees.

Safe to run again: it creates what is missing, resets the app password to the one in .env, and makes the app
role the owner of the existing schema and tables (so data ingested by the admin account needs no re-ingest).
Never prints or logs the password.
"""

import psycopg
from psycopg import sql

_NOT_ADMIN = sql.SQL("NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION")


def _role_exists(conn: psycopg.Connection, role: str) -> bool:
    return conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is not None


def setup_roles(admin_conninfo: str, app_user: str, app_password: str, reader_role: str, schema: str) -> list[str]:
    """Create or update the roles; returns what was done, in plain words (role names only)."""
    if not app_password.strip():
        raise ValueError("POSTGRES_APP_PASSWORD is empty in .env")
    done = []
    app, reader = sql.Identifier(app_user), sql.Identifier(reader_role)
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        verb = "ALTER ROLE {} WITH LOGIN PASSWORD {} {}" if _role_exists(conn, app_user) else \
            "CREATE ROLE {} WITH LOGIN PASSWORD {} {}"
        conn.execute(sql.SQL(verb).format(app, sql.Literal(app_password), _NOT_ADMIN))
        done.append(f"login role {app_user}: {'updated' if verb.startswith('ALTER') else 'created'} (not a superuser)")

        if not _role_exists(conn, reader_role):
            conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(reader))
            done.append(f"reader role {reader_role}: created")
        conn.execute(sql.SQL("GRANT {} TO {}").format(reader, app))
        done.append(f"{app_user} may switch to {reader_role}")

        db = conn.execute("SELECT current_database()").fetchone()[0]
        conn.execute(sql.SQL("GRANT CONNECT, CREATE ON DATABASE {} TO {}").format(sql.Identifier(db), app))
        done.append(f"{app_user} may create schemas in database {db}")

        if conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone():
            conn.execute(sql.SQL("ALTER SCHEMA {} OWNER TO {}").format(sql.Identifier(schema), app))
            tables = [r[0] for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY 1", (schema,))]
            for table in tables:
                conn.execute(sql.SQL("ALTER TABLE {}.{} OWNER TO {}").format(
                    sql.Identifier(schema), sql.Identifier(table), app))
            done.append(f"schema {schema} and its {len(tables)} tables now owned by {app_user}")
    return done
