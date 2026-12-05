"""User accounts: lookup, creation and changes, stored in the ``users`` table."""

import argparse
import logging
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import ValidationError
from sqlalchemy import text

from copilot.auth import hash_password
from copilot.db import error_summary, get_engine
from copilot.settings import get_settings

# Run as a script this module is ``__main__``, which names nothing in a log.
logger = logging.getLogger("copilot.users")

MIN_PASSWORD_LENGTH = 12
Role = Literal["customer", "reviewer", "admin"]

# Mirrors the CHECK in migration 0003; keep the two in step.
USERNAME_PATTERN: re.Pattern[str] = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")

_COLUMNS = (
    "id, username, role, disabled_at IS NOT NULL AS disabled, password_hash, created_at"
)


class DuplicateUsername(Exception):
    """The username is already taken."""


@dataclass(frozen=True)
class User:
    """One account; ``disabled`` users cannot log in."""

    id: int
    username: str
    role: Role
    disabled: bool
    password_hash: str
    created_at: datetime


def normalize_username(raw: str) -> str:
    """Return ``raw`` stripped and lower-cased; does not check the pattern."""
    return raw.strip().lower()


class UserStore(Protocol):
    """Where accounts live; lookups return ``None`` for an unknown user."""

    def by_username(self, username: str) -> User | None:
        """Return the user with this exact username, or ``None``."""
        ...

    def by_id(self, user_id: int) -> User | None:
        """Return the user with this id, or ``None``."""
        ...

    def all(self) -> list[User]:
        """Return every user, ordered by id."""
        ...

    def create(self, username: str, role: Role, password_hash: str) -> User:
        """Store and return a new enabled user; raise DuplicateUsername if taken."""
        ...

    def update(
        self, user_id: int, *, role: Role | None = None, disabled: bool | None = None
    ) -> User | None:
        """Change only the given fields and return the user; ``None`` if unknown."""
        ...

    def set_password(self, user_id: int, password_hash: str) -> bool:
        """Replace the stored hash; return ``False`` if the id is unknown."""
        ...

    def has_admin(self) -> bool:
        """Return whether an enabled admin exists."""
        ...


class SqlUserStore:
    """``UserStore`` backed by Postgres at ``database_url``."""

    def __init__(self, database_url: str) -> None:
        """Remember the database; connections are made per call."""
        self._url = database_url

    def _one(self, sql: str, params: dict[str, object]) -> User | None:
        """Run a statement that returns at most one user row."""
        with get_engine(self._url).begin() as connection:
            row = connection.execute(text(sql), params).mappings().first()
        return User(**row) if row is not None else None

    def by_username(self, username: str) -> User | None:
        """Return the user with this exact username, or ``None``."""
        return self._one(
            f"SELECT {_COLUMNS} FROM users WHERE username = :username",
            {"username": username},
        )

    def by_id(self, user_id: int) -> User | None:
        """Return the user with this id, or ``None``."""
        return self._one(
            f"SELECT {_COLUMNS} FROM users WHERE id = :user_id", {"user_id": user_id}
        )

    def all(self) -> list[User]:
        """Return every user, ordered by id."""
        with get_engine(self._url).connect() as connection:
            rows = connection.execute(
                text(f"SELECT {_COLUMNS} FROM users ORDER BY id")
            ).mappings()
            return [User(**row) for row in rows]

    def create(self, username: str, role: Role, password_hash: str) -> User:
        """Store and return a new enabled user; raise DuplicateUsername if taken."""
        # ON CONFLICT rather than catching IntegrityError: a CHECK failure still
        # raises, but a taken name is an ordinary outcome here.
        user = self._one(
            "INSERT INTO users (username, role, password_hash)"
            " VALUES (:username, :role, :password_hash)"
            " ON CONFLICT (username) DO NOTHING"
            f" RETURNING {_COLUMNS}",
            {"username": username, "role": role, "password_hash": password_hash},
        )
        if user is None:
            raise DuplicateUsername(username)
        return user

    def update(
        self, user_id: int, *, role: Role | None = None, disabled: bool | None = None
    ) -> User | None:
        """Change only the given fields and return the user; ``None`` if unknown."""
        assignments: list[str] = []
        params: dict[str, object] = {"user_id": user_id}
        if role is not None:
            assignments.append("role = :role")
            params["role"] = role
        if disabled is not None:
            # Keeps the original disable time when the account is already disabled.
            assignments.append(
                "disabled_at = CASE WHEN :disabled"
                " THEN COALESCE(disabled_at, now()) ELSE NULL END"
            )
            params["disabled"] = disabled
        if not assignments:
            return self.by_id(user_id)
        return self._one(
            f"UPDATE users SET {', '.join(assignments)} WHERE id = :user_id"
            f" RETURNING {_COLUMNS}",
            params,
        )

    def set_password(self, user_id: int, password_hash: str) -> bool:
        """Replace the stored hash; return ``False`` if the id is unknown."""
        with get_engine(self._url).begin() as connection:
            result = connection.execute(
                text("UPDATE users SET password_hash = :hash WHERE id = :user_id"),
                {"hash": password_hash, "user_id": user_id},
            )
        return result.rowcount == 1

    def has_admin(self) -> bool:
        """Return whether an enabled admin exists."""
        with get_engine(self._url).connect() as connection:
            return bool(
                connection.scalar(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM users"
                        " WHERE role = 'admin' AND disabled_at IS NULL)"
                    )
                )
            )


def create_admin(store: UserStore, username: str, password: str) -> bool:
    """Create the first admin; return ``False`` and change nothing if one exists.

    Raises ``ValueError`` for a username outside ``USERNAME_PATTERN`` or a password
    under 12 characters; the message never contains the password. Raises
    ``DuplicateUsername`` when another account already holds the name.
    """
    username = normalize_username(username)
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError(
            "username must be 3-64 characters from a-z, 0-9, '.', '_' and '-',"
            " starting with a letter or digit"
        )
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if store.has_admin():
        return False
    store.create(username, "admin", hash_password(password))
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """Run ``create-admin`` with ADMIN_USERNAME and ADMIN_PASSWORD from the environment.

    Return the exit status; failures are logged without the password or the URL.
    """
    parser = argparse.ArgumentParser(prog="python -m copilot.users")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-admin", help="create the first admin account")
    parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    try:
        settings = get_settings()
    except ValidationError as exc:
        # str(exc) quotes each rejected value, so a mistyped secret would be logged.
        fields = sorted(
            {str(error["loc"][0]) for error in exc.errors() if error["loc"]}
        )
        logger.error("invalid settings: %s", ", ".join(fields) or "unknown")
        return 1
    url = settings.database_url or ""
    try:
        if not url:
            raise ValueError("DATABASE_URL is not set")
        if not settings.admin_username:
            raise ValueError("ADMIN_USERNAME is not set")
        if settings.admin_password is None:
            raise ValueError("ADMIN_PASSWORD is not set")
        try:
            get_engine(url)
        except ValueError as exc:
            # Its message quotes pieces of the URL, password included.
            raise ValueError(
                f"DATABASE_URL is invalid: {error_summary(url, exc)}"
            ) from None
        username = settings.admin_username
        created = create_admin(
            SqlUserStore(url), username, settings.admin_password.get_secret_value()
        )
    except DuplicateUsername as exc:
        logger.error(
            "username '%s' is already used by an account that is not an enabled admin; "
            "nothing changed",
            exc,
        )
        return 1
    except ValueError as exc:
        logger.error("create-admin failed: %s", exc)
        return 1
    except Exception as exc:
        logger.error("create-admin failed: %s", error_summary(url, exc))
        return 1
    if created:
        logger.info("created admin '%s'", normalize_username(username))
    else:
        logger.info("an admin already exists; nothing changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
