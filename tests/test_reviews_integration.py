"""A held run resumes through the real Postgres checkpointer."""

from pathlib import Path
from typing import Any

import pytest
from pdf_fixture import directive_pdf
from pydantic import SecretStr
from sqlalchemy import text
from test_routes_auth import PASSWORD, SECRET, Client
from test_routes_runs import PASSAGE, QUESTION

from copilot import auth
from copilot.api import create_app
from copilot.db import get_engine
from copilot.ingest import ingest
from copilot.judges.fake import FakeJudge
from copilot.llm import FakeEmbedder
from copilot.migrate import migrate
from copilot.runs import SqlRunStore
from copilot.settings import Settings
from copilot.users import SqlUserStore

pytestmark = pytest.mark.integration


def build_app(database: str) -> Any:
    return create_app(
        Settings(
            auth_secret=SecretStr(SECRET),
            database_url=database,
            embed_model_name="fake-embed",
            llm_provider="fake",
            judge="fake",
        )
    )


def test_a_held_run_resumes_through_the_postgres_saver_in_a_rebuilt_app(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("copilot.routes.deps.hybrid", lambda *a: [PASSAGE])
    monkeypatch.setattr("copilot.routes.deps.get_judge", lambda s, p: FakeJudge(0.0))
    migrate(database)
    users = SqlUserStore(database)
    for name, role in (("alice", "customer"), ("revie", "reviewer")):
        users.create(name, role, auth.hash_password(PASSWORD))  # type: ignore[arg-type]
    first = build_app(database)
    alice = Client(first)
    assert alice.login("alice").status_code == 200
    asked = alice.post("/api/ask", json={"question": QUESTION})
    assert asked.json() == {"run_id": 1, "status": "pending_review"}
    first.state.pool.close()

    # A new app has a new pipeline and pool: nothing but the database carries over.
    second = build_app(database)
    revie = Client(second)
    assert revie.login("revie").status_code == 200
    try:
        queue = revie.get("/api/reviews").json()
        assert [i["run_id"] for i in queue["items"]] == [1]
        assert queue["total"] == 1
        assert queue["next_cursor"] is None
        done = revie.post("/api/reviews/1", json={"decision": "approve"})
        assert (done.status_code, done.json()) == (
            200,
            {"run_id": 1, "status": "approved"},
        )
    finally:
        second.state.pool.close()
    run = SqlRunStore(database).get(1)
    assert run is not None and run.status == "approved"
    assert alice.get("/api/runs/1").json()["answer"] == "A fake answer."


def test_a_review_still_works_after_the_databases_connections_were_killed(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("copilot.routes.deps.hybrid", lambda *a: [PASSAGE])
    monkeypatch.setattr("copilot.routes.deps.get_judge", lambda s, p: FakeJudge(0.0))
    migrate(database)
    users = SqlUserStore(database)
    for name, role in (("alice", "customer"), ("revie", "reviewer")):
        users.create(name, role, auth.hash_password(PASSWORD))  # type: ignore[arg-type]
    app = build_app(database)
    try:
        alice, revie = Client(app), Client(app)
        assert alice.login("alice").status_code == 200
        assert revie.login("revie").status_code == 200
        asked = alice.post("/api/ask", json={"question": QUESTION})
        assert asked.json()["status"] == "pending_review"
        # A database restart drops every pooled connection: simulate it.
        with get_engine(database).connect() as admin:
            admin.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                    " WHERE datname = current_database()"
                    " AND pid <> pg_backend_pid()"
                )
            )
        done = revie.post("/api/reviews/1", json={"decision": "approve"})
        assert (done.status_code, done.json()["status"]) == (200, "approved")
    finally:
        app.state.pool.close()


def test_a_held_run_is_approved_after_the_chunks_were_replaced(
    database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A re-ingest gives chunks new ids while a held draft still cites the old.
    monkeypatch.setattr("copilot.routes.deps.hybrid", lambda *a: [PASSAGE])
    monkeypatch.setattr("copilot.routes.deps.get_judge", lambda s, p: FakeJudge(0.0))
    monkeypatch.setenv("EMBED_DIM", "8")
    migrate(database)
    users = SqlUserStore(database)
    for name, role in (("alice", "customer"), ("revie", "reviewer")):
        users.create(name, role, auth.hash_password(PASSWORD))  # type: ignore[arg-type]
    pdf = directive_pdf(tmp_path / "directive.pdf")
    ingest([pdf], database, FakeEmbedder(8), "fake-embed")
    app = build_app(database)
    try:
        alice, revie = Client(app), Client(app)
        assert alice.login("alice").status_code == 200
        assert revie.login("revie").status_code == 200
        asked = alice.post("/api/ask", json={"question": QUESTION})
        assert asked.json()["status"] == "pending_review"
        ingest([pdf], database, FakeEmbedder(8), "fake-embed", force=True)
        done = revie.post("/api/reviews/1", json={"decision": "approve"})
        assert (done.status_code, done.json()["status"]) == (200, "approved")
        [citation] = alice.get("/api/runs/1").json()["citations"]
        assert citation["section"] == PASSAGE.section
    finally:
        app.state.pool.close()
