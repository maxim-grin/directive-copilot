"""Login, logout and who-am-I."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from copilot.auth import TOKEN_TTL, issue_token, verify_password
from copilot.routes.deps import (
    COOKIE,
    Empty,
    Store,
    auth_secret,
    current_user,
    request_settings,
)
from copilot.users import Role, User, normalize_username

public = APIRouter(prefix="/api/auth", tags=["auth"])
protected = APIRouter(
    prefix="/api/auth", tags=["auth"], dependencies=[Depends(current_user)]
)


class Credentials(BaseModel):
    """Login body. The length cap keeps Argon2 off megabyte-sized inputs."""

    # NUL cannot be stored in Postgres text; unchecked it reaches the query as a 500.
    username: str = Field(max_length=256, pattern=r"^[^\x00]*$")
    password: str = Field(min_length=1, max_length=1024)


class Me(BaseModel):
    """The logged-in user, without anything secret."""

    username: str
    role: Role


@public.post("/login", responses={401: {"description": "Bad credentials"}})
def login(
    body: Credentials,
    request: Request,
    response: Response,
    store: Store,
) -> Me:
    """Set the session cookie; every failure gets the same 401."""
    settings = request_settings(request)
    secret = auth_secret(settings)
    user = store.by_username(normalize_username(body.username))
    # Verify even for an unknown user so timing does not reveal who exists.
    ok = verify_password(body.password, user.password_hash if user else None)
    if user is None or user.disabled or not ok:
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    response.set_cookie(
        COOKIE,
        issue_token(user.id, secret),
        max_age=int(TOKEN_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return Me(username=user.username, role=user.role)


@protected.post("/logout", status_code=204)
def logout(_body: Empty, request: Request, response: Response) -> None:
    """Clear the session cookie."""
    response.delete_cookie(
        COOKIE,
        httponly=True,
        samesite="lax",
        secure=request_settings(request).cookie_secure,
        path="/",
    )


@protected.get("/me")
def me(user: Annotated[User, Depends(current_user)]) -> Me:
    """Return the logged-in user."""
    return Me(username=user.username, role=user.role)
