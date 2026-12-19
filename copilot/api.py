"""The web app: health checks, the JSON API and the built page.

Importing this module must not read the environment or open a connection,
because the OpenAPI schema is generated from it with nothing configured.
"""

import asyncio
import logging
import os
import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Scope

from copilot.cleaner import expire_loop
from copilot.db import database_ready
from copilot.graph import Pipeline
from copilot.routes import admin as admin_routes
from copilot.routes import auth as auth_routes
from copilot.routes import reviews as review_routes
from copilot.routes import runs as run_routes
from copilot.runs import RunStore, SqlRunStore
from copilot.settings import Settings, get_settings
from copilot.users import UserStore

logger = logging.getLogger("copilot.api")

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"
# Not installed metadata: the project is a source layout, so the image copies this.
PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def project_version() -> str:
    """Return ``[project].version`` of ``PYPROJECT``.

    Raises ``OSError`` or ``KeyError`` if it is missing or has none, so a broken image
    fails to start instead of showing a made-up version.
    """
    return str(
        tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    )


class Liveness(BaseModel):
    """The process is up."""

    status: Literal["ok"]
    version: str


class Readiness(BaseModel):
    """Whether the app can serve requests that need the database."""

    status: Literal["ready", "unavailable"]


class _Page(StaticFiles):
    """Built page files; other paths outside ``assets/`` get ``index.html``."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        """Return the file at ``path`` inside the directory, else ``index.html``.

        A missing path under ``assets/`` raises a 404 instead. ``index.html``
        is sent with ``Cache-Control: no-cache``.
        """
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # A page cached from an older release asks for scripts that are
            # gone; HTML in their place leaves it blank.
            if exc.status_code != 404 or path.startswith(f"assets{os.sep}"):
                raise
            path = "index.html"
            response = await super().get_response(path, scope)
        # Without this a browser may reuse the page, old script names included.
        if path == "index.html":
            response.headers["cache-control"] = "no-cache"
        return response


def create_app(
    settings: Settings | None = None,
    static_dir: Path | None = None,
    users: UserStore | None = None,
    runs: RunStore | None = None,
    pipeline: Pipeline | None = None,
) -> FastAPI:
    """Build the app.

    Without ``settings`` the environment is read on each readiness check. The
    page is served only if ``static_dir`` (default ``web/dist``) exists now.
    ``users``, ``runs`` and ``pipeline`` replace the database-backed user and
    run stores and the pipeline built from the settings. Startup fails unless
    the settings are valid and ``AUTH_SECRET`` is set. While running, stale
    runs are expired if there is a run store or ``DATABASE_URL``.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Refuse to start on invalid settings or no signing key; run the cleaner."""
        needs_secret = "AUTH_SECRET must be set, at least 32 characters"
        problem = needs_secret
        try:
            current = settings or get_settings()
        except ValidationError as exc:
            # The error text embeds the rejected value, i.e. the secret: log
            # only the field names and drop the chained exception.
            fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
            problem = f"invalid settings: {', '.join(fields)}"
            logger.error(problem)
            if "auth_secret" in fields:
                problem = f"{problem}; {needs_secret}"
            current = None
        # Raised out here so the validation error is not even the context.
        if current is None or current.auth_secret is None:
            raise RuntimeError(problem) from None
        url = current.database_url or ""
        store = SqlRunStore(url) if runs is None and url else runs
        cleaner = (
            None
            if store is None
            else asyncio.create_task(
                expire_loop(store, url, timedelta(hours=current.review_ttl_hours))
            )
        )
        try:
            yield
        finally:
            pool = app.state.pool
            if pool is not None:
                await asyncio.to_thread(pool.close)
            if cleaner is not None:
                cleaner.cancel()
                with suppress(asyncio.CancelledError):
                    await cleaner

    app = FastAPI(title="Directive Copilot", lifespan=lifespan)

    # The default 422 body echoes each rejected value in ``input``, which for
    # login is the password.
    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        """Answer 422 with where and why, never the rejected value."""
        detail = [{k: e[k] for k in ("loc", "msg", "type")} for e in exc.errors()]
        return JSONResponse({"detail": detail}, status_code=422)

    version = project_version()
    app.state.settings = settings
    app.state.users = users
    app.state.runs = runs
    app.state.pipeline = pipeline
    app.state.pool = None
    app.include_router(auth_routes.public)
    app.include_router(auth_routes.protected)
    app.include_router(admin_routes.router)
    app.include_router(run_routes.router)
    app.include_router(review_routes.router)

    # async: stays answerable when slow requests have used up the thread pool.
    @app.get("/healthz")
    async def healthz() -> Liveness:
        """Liveness: checks nothing outside the process."""
        return Liveness(status="ok", version=version)

    # def: a slow database must not block the event loop.
    @app.get("/readyz", responses={503: {"model": Readiness}})
    def readyz(response: Response) -> Readiness:
        """Readiness: the database answers. The model gateway is not checked."""
        if database_ready((settings or get_settings()).database_url):
            return Readiness(status="ready")
        response.status_code = 503
        return Readiness(status="unavailable")

    # Keep after every other /api route, or it shadows them. Without it an
    # unknown API path would get the page with a 200.
    def unknown_api_path() -> None:
        """Answer any unmatched API path with a JSON 404."""
        raise HTTPException(status_code=404)

    for pattern in ("/api", "/api/{path:path}"):
        app.add_api_route(
            pattern,
            unknown_api_path,
            methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            include_in_schema=False,
        )

    directory = static_dir or STATIC_DIR
    if os.path.isdir(directory):
        app.mount("/", _Page(directory=directory))

    return app


app = create_app()
