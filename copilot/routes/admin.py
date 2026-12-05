"""Admin-only user management. Temporary passwords appear only in responses."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from copilot.auth import generate_password, hash_password
from copilot.routes.deps import Empty, Store, require_role
from copilot.users import (
    USERNAME_PATTERN,
    DuplicateUsername,
    Role,
    User,
    normalize_username,
)

router = APIRouter(
    prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_role("admin"))]
)

Admin = Annotated[User, Depends(require_role("admin"))]


class UserOut(BaseModel):
    """A user as an admin sees it: no password hash."""

    id: int
    username: str
    role: Role
    disabled: bool
    created_at: datetime


class NewUser(BaseModel):
    """Create body. The length cap bounds work before the real pattern check."""

    username: str = Field(max_length=256)
    role: Role


class Created(BaseModel):
    """A user plus the one-time password the admin hands over."""

    user: UserOut
    temporary_password: str


class Patch(BaseModel):
    """Fields to change; omitted or null fields stay as they are."""

    role: Role | None = None
    disabled: bool | None = None


def _out(user: User) -> UserOut:
    """Return the public view of ``user``."""
    return UserOut(
        id=user.id,
        username=user.username,
        role=user.role,
        disabled=user.disabled,
        created_at=user.created_at,
    )


@router.get("/users")
def list_users(store: Store) -> list[UserOut]:
    """Return every user."""
    return [_out(u) for u in store.all()]


@router.post(
    "/users",
    status_code=201,
    responses={409: {"description": "Username taken"}},
)
def create_user(body: NewUser, store: Store) -> Created:
    """Create a user with a random temporary password."""
    username = normalize_username(body.username)
    # fullmatch: ``$`` in the pattern would accept a trailing newline.
    if not USERNAME_PATTERN.fullmatch(username):
        raise HTTPException(status_code=422, detail="Invalid username")
    password = generate_password()
    try:
        user = store.create(username, body.role, hash_password(password))
    except DuplicateUsername:
        raise HTTPException(status_code=409, detail="Username taken") from None
    return Created(user=_out(user), temporary_password=password)


@router.patch(
    "/users/{user_id}",
    responses={404: {"description": "Unknown user"}, 409: {"description": "Self"}},
)
def patch_user(user_id: int, body: Patch, store: Store, caller: Admin) -> UserOut:
    """Change a user's role or disabled state."""
    if body.role is None and body.disabled is None:
        raise HTTPException(status_code=422, detail="Nothing to change")
    # An admin locking themselves out could leave nobody able to undo it.
    if user_id == caller.id and (
        body.disabled is True or (body.role is not None and body.role != "admin")
    ):
        raise HTTPException(status_code=409, detail="Cannot demote or disable yourself")
    user = store.update(user_id, role=body.role, disabled=body.disabled)
    if user is None:
        raise HTTPException(status_code=404, detail="Unknown user")
    return _out(user)


@router.post(
    "/users/{user_id}/reset-password",
    responses={404: {"description": "Unknown user"}},
)
def reset_password(user_id: int, _body: Empty, store: Store) -> Created:
    """Replace the user's password with a new random temporary one."""
    user = store.by_id(user_id)
    password = generate_password()
    if user is None or not store.set_password(user_id, hash_password(password)):
        raise HTTPException(status_code=404, detail="Unknown user")
    return Created(user=_out(user), temporary_password=password)
