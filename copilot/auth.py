"""Password hashing and signed session tokens."""

import secrets
import string
from datetime import UTC, datetime, timedelta
from functools import cache

import jwt
from pwdlib import PasswordHash

TOKEN_TTL = timedelta(hours=8)

_hasher = PasswordHash.recommended()
_ALPHABET = string.ascii_letters + string.digits


@cache
def _dummy_hash() -> str:
    """Built on first use so importing this module stays fast."""
    return _hasher.hash("dummy")


def hash_password(password: str) -> str:
    """Return an argon2 hash of the password."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Check a password; None (unknown user) still pays for a verification.

    Skipping the work for unknown users would leak which usernames exist
    through response time.
    """
    if password_hash is None:
        _hasher.verify(password, _dummy_hash())
        return False
    return bool(_hasher.verify(password, password_hash))


def generate_password() -> str:
    """Return a random 16-character alphanumeric password."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(16))


def issue_token(user_id: int, secret: str, now: datetime | None = None) -> str:
    """Return an HS256 token for the user that expires after TOKEN_TTL."""
    exp = (now or datetime.now(UTC)) + TOKEN_TTL
    return jwt.encode({"sub": str(user_id), "exp": exp}, secret, algorithm="HS256")


def read_token(token: str, secret: str) -> int | None:
    """Return the user id in a valid token, or None for any invalid one."""
    try:
        claims = jwt.decode(
            token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]}
        )
        return int(claims["sub"])
    except (jwt.PyJWTError, ValueError):
        return None
