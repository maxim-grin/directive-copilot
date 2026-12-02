"""User accounts: lookup, creation and changes, stored in the ``users`` table."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from sqlalchemy import text

from copilot.db import get_engine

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
