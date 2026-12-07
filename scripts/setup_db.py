"""Create the Postgres roles the app uses (M8). Run once after ./dev.ps1 up, and again after changing
POSTGRES_APP_PASSWORD in .env:

    ./dev.ps1 db-setup

Connects with the admin account (POSTGRES_USER / POSTGRES_PASSWORD). The app itself never uses that account.
"""

import sys

from psycopg.conninfo import make_conninfo
from pydantic import ValidationError

from org_intel.config.settings import PostgresAdminSettings, get_settings
from org_intel.stores.db_setup import setup_roles


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        admin, app = PostgresAdminSettings(), get_settings()
    except ValidationError as exc:
        missing = ", ".join(str(e["loc"][0]).upper() for e in exc.errors())
        print(f"Missing in .env: {missing}. Add it (see .env.example), save the file, and run this again.")
        return 1
    conninfo = make_conninfo(host=admin.postgres_host, port=admin.postgres_port, dbname=admin.postgres_db,
                             user=admin.postgres_user, password=admin.postgres_password.get_secret_value())
    for line in setup_roles(conninfo, app.postgres_app_user, app.postgres_app_password.get_secret_value(),
                            app.postgres_reader_role, app.postgres_schema):
        print(f"ok  {line}")
    print("Database roles ready. The app now connects as", app.postgres_app_user)
    return 0


if __name__ == "__main__":
    sys.exit(main())
