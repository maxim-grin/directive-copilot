"""The web app: health checks, the JSON API and the built page.

Importing this module must not read the environment or open a connection,
because the OpenAPI schema is generated from it with nothing configured.
"""

import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Scope

from copilot.db import database_ready
from copilot.settings import Settings, get_settings

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"


class Liveness(BaseModel):
    """The process is up."""

    status: Literal["ok"]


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
    settings: Settings | None = None, static_dir: Path | None = None
) -> FastAPI:
    """Build the app.

    Without ``settings`` the environment is read on each readiness check. The
    page is served only if ``static_dir`` (default ``web/dist``) exists now.
    """
    app = FastAPI(title="Directive Copilot")

    # async: stays answerable when slow requests have used up the thread pool.
    @app.get("/healthz")
    async def healthz() -> Liveness:
        """Liveness: checks nothing outside the process."""
        return Liveness(status="ok")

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
