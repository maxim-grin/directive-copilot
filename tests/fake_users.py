"""In-memory ``UserStore`` for unit tests, behaving like ``SqlUserStore``."""

from dataclasses import replace
from datetime import UTC, datetime
from functools import cache

from copilot import auth
from copilot.users import DuplicateUsername, Role, User


@cache
def hashed(password: str) -> str:
    """Return ``auth.hash_password(password)``, computed once per test session.

    Argon2 is slow on purpose, and every route fixture used to pay for it per user
    per test. Verification only needs a valid hash of the password, so users that
    share a password may share a hash.
    """
    return auth.hash_password(password)


class FakeUserStore:
    """Keeps users in memory; like ``SqlUserStore``, expects normalised usernames."""

    def __init__(self) -> None:
        """Start with no users; ids count up from 1."""
        self._users: dict[int, User] = {}
        self._next_id = 1

    def by_username(self, username: str) -> User | None:
        """Return the user with this exact username, or ``None``."""
        return next((u for u in self._users.values() if u.username == username), None)

    def by_id(self, user_id: int) -> User | None:
        """Return the user with this id, or ``None``."""
        return self._users.get(user_id)

    def all(self) -> list[User]:
        """Return every user, ordered by id."""
        return [self._users[user_id] for user_id in sorted(self._users)]

    def create(self, username: str, role: Role, password_hash: str) -> User:
        """Store and return a new enabled user; raise DuplicateUsername if taken."""
        if self.by_username(username) is not None:
            raise DuplicateUsername(username)
        user = User(
            id=self._next_id,
            username=username,
            role=role,
            disabled=False,
            password_hash=password_hash,
            created_at=datetime.now(UTC),
        )
        self._users[user.id] = user
        self._next_id += 1
        return user

    def update(
        self, user_id: int, *, role: Role | None = None, disabled: bool | None = None
    ) -> User | None:
        """Change only the given fields and return the user; ``None`` if unknown."""
        user = self._users.get(user_id)
        if user is None:
            return None
        updated = replace(
            user,
            role=user.role if role is None else role,
            disabled=user.disabled if disabled is None else disabled,
        )
        self._users[user_id] = updated
        return updated

    def set_password(self, user_id: int, password_hash: str) -> bool:
        """Replace the stored hash; return ``False`` if the id is unknown."""
        user = self._users.get(user_id)
        if user is None:
            return False
        self._users[user_id] = replace(user, password_hash=password_hash)
        return True

    def has_admin(self) -> bool:
        """Return whether an enabled admin exists."""
        return any(u.role == "admin" and not u.disabled for u in self._users.values())
