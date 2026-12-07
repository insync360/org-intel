"""Password hashing with bcrypt: the format Caddy used in M10 ($2a$/$2b$), so those hashes keep working."""

import bcrypt

# Checked when the username doesn't exist, so a wrong username takes as long as a wrong password
_DUMMY = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt(rounds=12)).decode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str | None) -> bool:
    """True if the password matches. A missing or broken hash is a normal 'no', never an error."""
    try:
        ok = bcrypt.checkpw(password.encode("utf-8"), (hashed or _DUMMY).encode("utf-8"))
    except ValueError:  # not a bcrypt hash
        return False
    return ok and hashed is not None


def looks_like_bcrypt(value: str | None) -> bool:
    return bool(value) and value.startswith(("$2a$", "$2b$", "$2y$")) and len(value) == 60
