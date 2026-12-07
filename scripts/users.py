"""M12: manage who can sign in, from the terminal (the Admin page does the same in the browser).

    ./dev.ps1 users                               list everyone
    ./dev.ps1 users add ana --role "Quality engineer" [--name "Ana Ruiz"]
    ./dev.ps1 users password ana                  set a new password
    ./dev.ps1 users role ana "Procurement manager"
    ./dev.ps1 users disable ana   /   ./dev.ps1 users enable ana

Passwords are typed at a hidden prompt (twice), or read from the first line of --password-file. They are never
printed. Roles are the labels in config/client.yaml (ui.roles).
"""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from org_intel.accounts.service import AccountError, Accounts  # noqa: E402
from org_intel.accounts.stores import PostgresAccountStore  # noqa: E402
from org_intel.accounts.models import UsernameTakenError  # noqa: E402
from org_intel.config.client_config import load_client_config  # noqa: E402
from org_intel.config.settings import get_settings  # noqa: E402
from org_intel.stores.postgres_store import postgres_conninfo  # noqa: E402


def read_password(path: str | None) -> str:
    if path:
        return Path(path).read_text(encoding="utf-8").splitlines()[0]
    first = getpass.getpass("New password: ")
    if first != getpass.getpass("Again: "):
        sys.exit("The two passwords differ. Nothing changed.")
    return first


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", default="list", choices=["list", "add", "password", "role", "disable", "enable"])
    parser.add_argument("username", nargs="?")
    parser.add_argument("new_role", nargs="?", help="for 'role': the new role")
    parser.add_argument("--role", help="for 'add': the role (a label from ui.roles)")
    parser.add_argument("--name", default="", help="for 'add': the name shown in the app")
    parser.add_argument("--password-file", help="read the password from this file instead of a prompt")
    args = parser.parse_args()

    settings = get_settings()
    config = load_client_config(settings.client_config_path)
    store = PostgresAccountStore(postgres_conninfo(settings))
    store.ensure_schema()
    accounts = Accounts(store, config.accounts, config.ui.roles)

    if args.action == "list":
        users = accounts.list_users()
        for u in users:
            print(f"{u.username:<20} {u.display_name:<24} {u.role:<22} {'disabled' if u.disabled else ''}")
        print(f"{len(users)} user(s). Roles: {', '.join(r.label for r in config.ui.roles)}")
        return
    if not args.username:
        sys.exit(f"'{args.action}' needs a username")
    try:
        if args.action == "add":
            if not args.role:
                sys.exit("add needs --role")
            user = accounts.add_user(args.username, args.name, args.role, read_password(args.password_file))
            print(f"Added {user.username} ({user.role}).")
            return
        found = store.find_user(args.username)
        if not found:
            sys.exit(f"No user '{args.username}'")
        uid = found[0].id
        if args.action == "password":
            accounts.update_user(None, uid, password=read_password(args.password_file))
        elif args.action == "role":
            accounts.update_user(None, uid, role=args.new_role or args.role)
        else:
            accounts.update_user(None, uid, disabled=args.action == "disable")
        print(f"{args.username}: {args.action} done. Their open sessions were signed out.")
    except (AccountError, UsernameTakenError) as exc:
        sys.exit(f"Not done: {exc}")


if __name__ == "__main__":
    main()
