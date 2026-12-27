"""The metrics views: what they compute, what they hide, who may read them."""

import importlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from conftest import execute_on_server, rows
from psycopg import errors
from sqlalchemy import URL, Connection, create_engine, make_url, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from copilot.graph import _OFF_TOPIC_ANSWER
from copilot.migrate import alembic_config

pytestmark = pytest.mark.integration

PASSWORD = "reader-test-pw"
RUNS_COLUMNS = [
    "id", "created_at", "status", "answerable", "off_topic", "was_held",
    "held_reason", "review_decision", "seconds_to_answer", "input_tokens",
    "output_tokens", "cost_usd", "cost_unknown", "finished_at", "search_seconds",
    "answer_seconds", "grade_seconds", "failure_reason",
]  # fmt: skip
PASSAGES_COLUMNS = ["run_id", "rank", "directive", "section"]
USAGE_COLUMNS = [
    "run_id", "created_at", "node", "kind", "model", "input_tokens",
    "output_tokens", "cost_usd",
]  # fmt: skip
T0 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def migrated(database: str, role: None) -> Iterator[Connection]:
    """A connection to a database migrated to 0010, with one user and question."""
    command.upgrade(alembic_config(database), "0010")
    engine = create_engine(database)
    with engine.connect() as connection:
        connection.execute(
            text(
                "INSERT INTO users (username, password_hash, role)"
                " VALUES ('asker', 'x', 'customer')"
            )
        )
        yield connection
    engine.dispose()


def add_run(
    connection: Connection,
    *,
    grade: dict[str, object] | None = None,
    draft: dict[str, object] | None = None,
    answer: str | None = None,
    created_at: datetime = T0,
    resolved_at: datetime | None = None,
    status: str = "answered",
) -> int:
    """Insert a question and a run; return the run id."""
    question = connection.execute(
        text("INSERT INTO questions (text) VALUES ('q') RETURNING id")
    ).scalar_one()
    final = None if answer is None else {"answer": answer, "citations": []}
    return int(
        connection.execute(
            text(
                "INSERT INTO runs (question_id, user_id, thread_id, status,"
                " draft, grade, final_answer, profile, created_at, resolved_at)"
                " VALUES (:q, (SELECT id FROM users), gen_random_uuid(), :status,"
                " CAST(:draft AS jsonb), CAST(:grade AS jsonb), CAST(:final AS jsonb),"
                " 'p', :created_at, :resolved_at) RETURNING id"
            ),
            {
                "q": question,
                "status": status,
                "draft": json.dumps(draft),
                "grade": json.dumps(grade),
                "final": json.dumps(final),
                "created_at": created_at,
                "resolved_at": resolved_at,
            },
        ).scalar_one()
    )


def add_usage(
    connection: Connection,
    run_id: int,
    cost: str | None,
    at: datetime = T0,
    tokens: int = 10,
) -> None:
    """Insert one model call for a run."""
    connection.execute(
        text(
            "INSERT INTO llm_usage (run_id, node, kind, provider, model,"
            " input_tokens, output_tokens, cost_usd, created_at)"
            " VALUES (:r, 'draft', 'chat', 'prov', 'm', :t, :t, :c, :at)"
        ),
        {"r": run_id, "t": tokens, "c": cost, "at": at},
    )


def grade(
    *,
    checks_ok: bool = True,
    supported: float | None = 0.9,
    on_topic: float | None = 0.9,
    confidence: float = 0.9,
    threshold: float = 0.8,
) -> dict[str, object]:
    """Return a stored grade; the default threshold differs from the app's 0.5."""
    return {
        "checks_ok": checks_ok,
        "supported": supported,
        "on_topic": on_topic,
        "confidence": confidence,
        "judge": "j",
        "threshold": threshold,
    }


def view_row(connection: Connection, run_id: int) -> dict[str, object]:
    """Return the run's row of ``metrics.runs``."""
    return dict(
        connection.execute(
            text("SELECT * FROM metrics.runs WHERE id = :id"), {"id": run_id}
        )
        .mappings()
        .one()
    )


def test_runs_view_marks_held_reasons_in_the_agreed_order(migrated: Connection) -> None:
    cases = {
        "quote check": grade(checks_ok=False, confidence=0.0),
        "supported": grade(supported=0.7, on_topic=None, confidence=0.6),
        "no verdict": grade(supported=0.9, on_topic=None, confidence=0.6),
        "on topic": grade(on_topic=0.7, confidence=0.6),
    }
    for reason, stored in cases.items():
        found = view_row(migrated, add_run(migrated, grade=stored))
        assert (found["was_held"], found["held_reason"]) == (True, reason)
    # 0.85 is above both the app's 0.5 and the stored 0.8, so it is not held.
    kept = view_row(migrated, add_run(migrated, grade=grade(confidence=0.85)))
    assert (kept["was_held"], kept["held_reason"]) == (False, None)
    # 0.6 would pass the app's 0.5, so only the stored 0.8 can hold it.
    held = view_row(migrated, add_run(migrated, grade=grade(confidence=0.6)))
    assert held["was_held"] is True


def test_off_topic_takes_both_apostrophes_and_older_refusals_do_not_match(
    migrated: Connection,
) -> None:
    straight = "Sorry, I can't help with that. More text."
    curly = "Sorry, I can\u2019t help with that. More text."
    older = "I couldn't find that in the directives."
    flags = [
        view_row(migrated, add_run(migrated, answer=a))["off_topic"]
        for a in (straight, curly, older)
    ]
    assert flags == [True, True, False]


def test_migration_off_topic_sentence_is_the_first_sentence_of_the_graph_reply() -> (
    None
):
    module = importlib.import_module("copilot.migrations.versions.0009_metrics_views")
    assert _OFF_TOPIC_ANSWER.split(".")[0] + "." == module.OFF_TOPIC_SENTENCE


def test_seconds_to_answer_uses_first_usage_not_resolved_at(
    migrated: Connection,
) -> None:
    run = add_run(migrated, resolved_at=T0 + timedelta(seconds=500))
    add_usage(migrated, run, "0.1", at=T0 + timedelta(seconds=7))
    add_usage(migrated, run, "0.1", at=T0 + timedelta(seconds=20))
    assert float(view_row(migrated, run)["seconds_to_answer"]) == 7  # type: ignore[arg-type]
    assert view_row(migrated, add_run(migrated))["seconds_to_answer"] is None


def test_cost_is_unknown_without_usage_or_with_any_null_cost(
    migrated: Connection,
) -> None:
    none = view_row(migrated, add_run(migrated))
    assert (none["cost_unknown"], none["input_tokens"], none["cost_usd"]) == (
        True,
        0,
        None,
    )
    partial = add_run(migrated)
    add_usage(migrated, partial, "0.25", tokens=3)
    add_usage(migrated, partial, None, tokens=4)
    found = view_row(migrated, partial)
    assert (found["cost_unknown"], found["input_tokens"], found["cost_usd"]) == (
        True,
        7,
        None,
    )
    full = add_run(migrated)
    add_usage(migrated, full, "0.25")
    add_usage(migrated, full, "0.5")
    found = view_row(migrated, full)
    assert (found["cost_unknown"], float(found["cost_usd"])) == (False, 0.75)  # type: ignore[arg-type]


def give_login(server: URL) -> None:
    """Let the reader log in; the ``role`` fixture undoes it."""
    execute_on_server(server, f"ALTER ROLE metrics_reader LOGIN PASSWORD '{PASSWORD}'")


def as_reader(database: str) -> Connection:
    """Open an autocommit connection to the database as the reader."""
    url = make_url(database).set(username="metrics_reader", password=PASSWORD)
    return create_engine(url, isolation_level="AUTOCOMMIT").connect()


def test_each_view_has_exactly_its_agreed_columns(migrated: Connection) -> None:
    def columns(view: str) -> list[str]:
        return rows(
            migrated,
            "SELECT column_name FROM information_schema.columns"
            f" WHERE table_schema = 'metrics' AND table_name = '{view}'"
            " ORDER BY ordinal_position",
        )

    assert columns("runs") == RUNS_COLUMNS
    assert columns("usage") == USAGE_COLUMNS
    assert columns("passages") == PASSAGES_COLUMNS
    assert rows(migrated, "SELECT viewname FROM pg_views WHERE schemaname = 'metrics'")


def marker_values(data_type: str, marker: str) -> str:
    """Return a SQL literal for a checkpoint column of this type."""
    if data_type in ("text", "character varying"):
        return f"'{marker}'"
    if data_type in ("json", "jsonb"):
        return f"to_jsonb('{marker}'::text)"
    return {"bytea": "'\\x00'::bytea", "integer": "999999", "bigint": "999999"}[
        data_type
    ]


def test_reader_sees_no_marker_in_any_view(
    server: URL, database: str, migrated: Connection
) -> None:
    markers: list[str] = []

    def mark(name: str) -> str:
        markers.append(f"MARK-{name}-{len(markers)}")
        return markers[-1]

    migrated.execute(
        text("UPDATE users SET username = :u"), {"u": mark("user").lower()}
    )
    run = add_run(
        migrated,
        grade={**grade(), "judge": mark("judge")},
        draft={"answerable": True, "text": mark("draft")},
        answer=mark("answer"),
    )
    migrated.execute(
        text("UPDATE runs SET final_answer = :f, judge = :j, profile = :p"),
        {
            "f": json.dumps(
                {"answer": mark("a"), "citations": [{"quote": mark("quote")}]}
            ),
            "j": mark("runjudge"),
            "p": mark("profile"),
        },
    )
    migrated.execute(text("UPDATE questions SET text = :t"), {"t": mark("question")})
    migrated.execute(
        text(
            "INSERT INTO reviews (run_id, decision, edited_answer, note, reviewer_id)"
            " VALUES (:r, 'edit', :e, :n, (SELECT id FROM users))"
        ),
        {"r": run, "e": mark("edited"), "n": mark("note")},
    )
    add_usage(migrated, run, "0.1")
    # The view shows failure_reason by design, so it only ever holds a fixed
    # word: the exposed value must be exactly that, never anything longer.
    migrated.execute(text("UPDATE runs SET failure_reason = 'StaleRun'"))
    migrated.execute(
        text(
            "INSERT INTO run_passages (run_id, rank, chunk_id, directive, section)"
            " VALUES (:r, 1, 1, 'D001', '1.1')"
        ),
        {"r": run},
    )
    for table in rows(
        migrated,
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        " AND tablename LIKE 'checkpoint%'",
    ):
        columns = migrated.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns"
                " WHERE table_schema = 'public' AND table_name = :t"
            ),
            {"t": table},
        ).all()
        values = [
            (
                marker_values(kind, mark(f"{table}-{name}"))
                if kind in ("text", "character varying", "json", "jsonb")
                else marker_values(kind, "")
            )
            for name, kind in columns
        ]
        migrated.execute(
            text(
                f'INSERT INTO "{table}" ({", ".join(c for c, _ in columns)})'
                f" VALUES ({', '.join(values)})"
            )
        )
    migrated.commit()
    give_login(server)
    reader = as_reader(database)
    try:
        views = rows(
            reader, "SELECT viewname FROM pg_views WHERE schemaname = 'metrics'"
        )
        assert len(views) == 3
        assert rows(reader, "SELECT DISTINCT failure_reason FROM metrics.runs") == [
            "StaleRun"
        ]
        for view in views:
            cells = [
                str(cell)
                for row in reader.execute(text(f"SELECT * FROM metrics.{view}"))
                for cell in row
            ]
            assert cells
            assert not [m for m in markers for c in cells if m.lower() in c.lower()]
    finally:
        reader.engine.dispose()


def test_reader_is_refused_on_every_table_in_public(
    server: URL, database: str, migrated: Connection
) -> None:
    run = add_run(migrated)
    add_usage(migrated, run, "0.1")
    migrated.commit()
    give_login(server)
    reader = as_reader(database)
    try:
        assert reader.execute(text("SELECT count(*) FROM metrics.runs")).scalar() == 1
        assert reader.execute(text("SELECT count(*) FROM metrics.usage")).scalar() == 1
        tables = rows(
            reader, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
        assert {"runs", "users", "questions"} <= set(tables)
        for table in tables:
            with pytest.raises(ProgrammingError) as refused:
                reader.execute(text(f'SELECT * FROM public."{table}"'))
            assert isinstance(refused.value.orig, errors.InsufficientPrivilege)
        reader.execute(text("SET default_transaction_read_only = off"))
        for statement in (
            "INSERT INTO runs (status) VALUES ('answered')",
            "UPDATE runs SET status = 'failed'",
            "DELETE FROM runs",
        ):
            with pytest.raises(ProgrammingError) as refused:
                reader.execute(text(statement))
            assert isinstance(refused.value.orig, errors.InsufficientPrivilege)
        # metrics.runs is a join view: Postgres says "not updatable" before it
        # checks grants, so only a refusal is asserted. The privilege test
        # below is what proves the grants.
        for statement in (
            "INSERT INTO metrics.runs (id) VALUES (1)",
            "UPDATE metrics.runs SET status = 'failed'",
            "DELETE FROM metrics.runs",
        ):
            with pytest.raises(DBAPIError):
                reader.execute(text(statement))
        for statement in (
            "INSERT INTO metrics.usage (run_id) VALUES (1)",
            "UPDATE metrics.usage SET node = 'x'",
            "DELETE FROM metrics.usage",
        ):
            with pytest.raises(ProgrammingError) as refused:
                reader.execute(text(statement))
            assert isinstance(refused.value.orig, errors.InsufficientPrivilege)
    finally:
        reader.engine.dispose()


def test_reader_privileges_are_select_on_the_views_and_nothing_else(
    migrated: Connection,
) -> None:
    def has(kind: str, name: str, privilege: str) -> bool:
        return bool(
            migrated.execute(
                text(f"SELECT has_{kind}_privilege('metrics_reader', :n, :p)"),
                {"n": name, "p": privilege},
            ).scalar()
        )

    writes = ["INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"]
    for view in ("metrics.runs", "metrics.usage", "metrics.passages"):
        assert has("table", view, "SELECT")
        assert not [p for p in writes if has("table", view, p)]
    assert has("schema", "metrics", "USAGE")
    assert not has("schema", "metrics", "CREATE")
    tables = rows(
        migrated, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )
    assert tables
    for table in tables:
        assert not [
            p for p in ["SELECT", *writes] if has("table", f"public.{table}", p)
        ]


def test_graded_run_is_always_held_or_not_held(migrated: Connection) -> None:
    no_conf = {k: v for k, v in grade().items() if k != "confidence"}
    no_thr = {k: v for k, v in grade().items() if k != "threshold"}
    for stored in (no_conf, no_thr, {**grade(), "threshold": None}, {}):
        found = view_row(migrated, add_run(migrated, grade=stored))
        assert found["was_held"] is True
        assert found["held_reason"] is not None
    kept = view_row(migrated, add_run(migrated, grade=grade()))
    assert (kept["was_held"], kept["held_reason"]) == (False, None)
    for run in (add_run(migrated, status="failed"), add_run(migrated, grade=None)):
        found = view_row(migrated, run)
        assert (found["was_held"], found["held_reason"]) == (None, None)


def test_held_run_whose_scores_all_pass_gets_the_no_verdict_reason(
    migrated: Connection,
) -> None:
    # Low confidence with every score above the threshold: nothing names a cause.
    only = grade(confidence=0.1, supported=0.9, on_topic=0.9, threshold=0.8)
    found = view_row(migrated, add_run(migrated, grade=only))
    assert (found["was_held"], found["held_reason"]) == (True, "no verdict")


def test_seconds_to_answer_prefers_finished_at(migrated: Connection) -> None:
    run = add_run(migrated)
    add_usage(migrated, run, "0.1", at=T0 + timedelta(seconds=7))
    migrated.execute(
        text("UPDATE runs SET finished_at = :f WHERE id = :id"),
        {"f": T0 + timedelta(seconds=30), "id": run},
    )
    assert float(view_row(migrated, run)["seconds_to_answer"]) == 30  # type: ignore[arg-type]


def test_reader_reads_passages_view(
    server: URL, database: str, migrated: Connection
) -> None:
    run = add_run(migrated)
    migrated.execute(
        text(
            "INSERT INTO run_passages (run_id, rank, chunk_id, directive, section)"
            " VALUES (:r, 1, 5, 'D001', '1.1')"
        ),
        {"r": run},
    )
    migrated.commit()
    give_login(server)
    reader = as_reader(database)
    try:
        found = reader.execute(text("SELECT * FROM metrics.passages")).all()
        assert [tuple(r) for r in found] == [(run, 1, "D001", "1.1")]
    finally:
        reader.engine.dispose()


def test_reader_can_still_read_runs_after_migration_0010(
    server: URL, database: str, role: None
) -> None:
    config = alembic_config(database)
    command.upgrade(config, "0009")
    command.upgrade(config, "0010")
    give_login(server)
    reader = as_reader(database)
    try:
        assert reader.execute(text("SELECT count(*) FROM metrics.runs")).scalar() == 0
    finally:
        reader.engine.dispose()
    command.downgrade(config, "0009")
    give_login(server)
    reader = as_reader(database)
    try:
        assert reader.execute(text("SELECT count(*) FROM metrics.runs")).scalar() == 0
    finally:
        reader.engine.dispose()
