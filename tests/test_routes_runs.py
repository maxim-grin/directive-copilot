"""Asking a question and reading run history over HTTP."""

import logging
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fake_runs import FakeRunStore
from fake_users import FakeUserStore, hashed
from langgraph.checkpoint.memory import InMemorySaver
from test_routes_auth import PASSWORD, Client, make_app

from copilot.graph import Pipeline
from copilot.judges.fake import FakeJudge
from copilot.llm import FakeChatModel, FakeEmbedder
from copilot.routes.runs import HeldOut
from copilot.runs import Status
from copilot.search import Passage
from copilot.usage import Price

PRICES = {"fake": Price(Decimal(1), Decimal(1))}
PASSAGE = Passage(
    chunk_id=7,
    directive="060",
    edition_date=date(2025, 3, 4),
    section="7.10",
    heading="Noise",
    text="Noise limits are set by Directive 038.",
    score=0.5,
)
QUESTION = "What limits noise?"
CITATION = {
    "quote": "Noise limits are set by Directive 038.",
    "directive": "060",
    "edition": "2025-03-04",
    "section": "7.10",
    "source_url": "https://static.aer.ca/prd/documents/directives/Directive060.pdf",
}
DB_PASSWORD = "0ddba11cafe"
# Port 1 refuses connections; nothing here should get as far as connecting.
URL = f"postgresql+psycopg://copilot:{DB_PASSWORD}@127.0.0.1:1/copilot"
CONFIGURED: dict[str, Any] = {
    "database_url": URL,
    "embed_model_name": "fake-embed",
    "llm_provider": "fake",
    "judge": "fake",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "AUTH_SECRET", "ENV"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def users() -> FakeUserStore:
    s = FakeUserStore()
    for name, role in (
        ("alice", "customer"),
        ("carol", "customer"),
        ("revie", "reviewer"),
        ("boss", "admin"),
    ):
        s.create(name, role, hashed(PASSWORD))  # type: ignore[arg-type]
    return s


@pytest.fixture
def runs(users: FakeUserStore) -> FakeRunStore:
    return FakeRunStore(users)


def pipeline(
    runs: FakeRunStore,
    model: FakeChatModel | None = None,
    passages: Sequence[Passage] = (PASSAGE,),
    prices: dict[str, Price] = PRICES,
    per_hour: int = 60,
) -> Pipeline:
    return Pipeline(
        runs,
        lambda question: list(passages),
        model or FakeChatModel(),
        prices,
        "test",
        per_hour,
        FakeJudge(),
        0.5,
        InMemorySaver(),
    )


def logged_in(app: Any, username: str) -> Client:
    c = Client(app)
    assert c.login(username).status_code == 200
    return c


@pytest.fixture
def app(users: FakeUserStore, runs: FakeRunStore) -> Any:
    return make_app(users, runs, pipeline(runs))


def ask(client: Client, question: str = QUESTION) -> Any:
    return client.post("/api/ask", json={"question": question})


def test_a_customer_gets_an_answer_with_citations_and_cost(
    app: Any, runs: FakeRunStore
) -> None:
    alice = logged_in(app, "alice")
    response = ask(alice, f"  {QUESTION}\n")
    assert response.status_code == 200
    cost = {"usd": 0.000015, "input_tokens": 10, "output_tokens": 5}
    assert response.json() == {
        "run_id": 1,
        "status": "answered",
        "answer": "A fake answer.",
        "answerable": True,
        "citations": [CITATION],
        "cost": cost,
    }
    detail = alice.get("/api/runs/1").json()
    assert detail.pop("created_at")
    assert detail == {
        "id": 1,
        "question": QUESTION,
        "status": "answered",
        "username": "alice",
        "cost_usd": 0.000015,
        "unseen": False,
        "answer": "A fake answer.",
        "answerable": True,
        "citations": [CITATION],
        "cost": cost,
        "usage": [
            {
                "node": "answer",
                "model": "fake",
                "input_tokens": 10,
                "output_tokens": 5,
                "cost_usd": 0.000015,
            }
        ],
    }


def test_ask_is_401_logged_out_and_403_for_reviewer_and_admin(
    app: Any, runs: FakeRunStore
) -> None:
    assert ask(Client(app)).status_code == 401
    for name in ("revie", "boss"):
        assert ask(logged_in(app, name)).status_code == 403
    assert runs.newest() == []


SPANISH = (
    "¿Cuál es la incertidumbre máxima del volumen mensual para los sistemas de gas?"
)
REFUSAL = "Sorry, I couldn't understand your question. Could you please rephrase it?"


def test_a_non_english_question_is_422_with_an_apology_and_stores_nothing(
    users: FakeUserStore, runs: FakeRunStore
) -> None:
    def retrieve(question: str) -> list[Passage]:
        raise AssertionError("retrieval ran for a refused question")

    refusing = Pipeline(
        runs,
        retrieve,
        FakeChatModel(),
        PRICES,
        "test",
        60,
        FakeJudge(),
        0.5,
        InMemorySaver(),
    )
    response = ask(logged_in(make_app(users, runs, refusing), "alice"), SPANISH)
    assert response.status_code == 422
    assert response.json() == {"detail": REFUSAL}
    assert runs.newest() == []


def test_a_non_english_question_past_the_cap_is_422_not_429(
    users: FakeUserStore, runs: FakeRunStore
) -> None:
    alice = logged_in(make_app(users, runs, pipeline(runs, per_hour=1)), "alice")
    assert ask(alice).status_code == 200
    response = ask(alice, SPANISH)
    assert response.status_code == 422
    assert response.json() == {"detail": REFUSAL}
    assert len(runs.newest()) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": " \n\t "},
        {"question": "q" * 501},
        {"question": "q" * 9},
        {"question": f" {'q' * 9} "},
        {"question": "secret\x00"},
        {"question": 7},
        {"question": "secret", "extra": 1},
        {},
    ],
)
def test_a_blank_oversized_or_nul_question_is_422_and_stores_nothing(
    app: Any, runs: FakeRunStore, body: dict[str, Any]
) -> None:
    response = logged_in(app, "alice").post("/api/ask", json=body)
    assert response.status_code == 422
    assert "secret" not in response.text and "qqq" not in response.text
    assert runs.newest() == []


def test_a_lone_surrogate_in_a_question_is_422(app: Any, runs: FakeRunStore) -> None:
    response = logged_in(app, "alice").post(
        "/api/ask",
        content=b'{"question": "\\ud800"}',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert runs.newest() == []


@pytest.mark.parametrize("length", [10, 500])
def test_a_question_at_either_length_limit_is_accepted(app: Any, length: int) -> None:
    # Not 'q' * n: the language check reads that as Turkish and refuses it.
    question = ("noise " * 100)[:length].strip().ljust(length, "e")
    assert ask(logged_in(app, "alice"), f" {question} ").status_code == 200


@pytest.mark.parametrize(
    "kw",
    [
        {"data": {"question": QUESTION}},
        # An HTML form can send text/plain whose bytes are valid JSON.
        {
            "content": b'{"question": "forged"}',
            "headers": {"content-type": "text/plain"},
        },
        {"content": b'{"question": "forged"}'},
    ],
)
def test_a_plain_form_post_to_ask_is_rejected(
    app: Any, runs: FakeRunStore, kw: dict[str, Any]
) -> None:
    assert logged_in(app, "alice").post("/api/ask", **kw).status_code == 422
    assert runs.newest() == []


def test_a_failed_run_is_502_with_its_id(
    users: FakeUserStore, runs: FakeRunStore
) -> None:
    app = make_app(users, runs, pipeline(runs, passages=()))
    response = ask(logged_in(app, "alice"))
    assert response.status_code == 502
    assert response.json() == {"detail": "Ask failed", "run_id": 1}


def test_past_the_cap_is_429_with_retry_after(
    users: FakeUserStore, runs: FakeRunStore
) -> None:
    alice = logged_in(make_app(users, runs, pipeline(runs, per_hour=1)), "alice")
    assert ask(alice).status_code == 200
    response = ask(alice)
    assert response.status_code == 429
    assert response.json() == {"detail": "Hourly limit reached"}
    assert response.headers["retry-after"] == "3600"
    assert len(runs.newest()) == 1


@pytest.mark.parametrize(
    ("missing", "variable"),
    [
        ({"database_url": None}, "DATABASE_URL"),
        ({"embed_model_name": None}, "EMBED_MODEL_NAME"),
        ({"llm_base_url": None}, "LLM_BASE_URL"),
        ({"llm_api_key": None}, "LLM_API_KEY"),
    ],
)
def test_ask_without_chat_settings_is_503_and_stores_no_run(
    users: FakeUserStore,
    runs: FakeRunStore,
    caplog: pytest.LogCaptureFixture,
    missing: dict[str, Any],
    variable: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pools: list[Any] = []
    monkeypatch.setattr(
        "copilot.routes.deps.ConnectionPool", lambda *a, **k: pools.append(a)
    )
    settings = CONFIGURED | {
        "llm_provider": "openai_compatible",
        "llm_base_url": "http://127.0.0.1:1",
        "llm_api_key": "key",
    }
    response = ask(logged_in(make_app(users, runs, **settings | missing), "alice"))
    assert response.status_code == 503
    assert response.json() == {"detail": "Asking is not configured"}
    assert variable in caplog.text
    assert runs.newest() == []
    # Every retry would leak another one.
    assert pools == []


def test_the_built_pipeline_searches_with_the_prefixed_embedding_and_is_kept(
    users: FakeUserStore, runs: FakeRunStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    searches: list[tuple[str, str, list[float], str]] = []

    def hybrid(
        url: str, question: str, vector: list[float], model_name: str
    ) -> list[Passage]:
        searches.append((url, question, vector, model_name))
        return [PASSAGE]

    monkeypatch.setattr("copilot.wiring.hybrid", hybrid)
    # No database here: the real saver would time out on its first checkpoint.
    monkeypatch.setattr(
        "copilot.routes.deps.PostgresSaver", lambda pool: InMemorySaver()
    )
    app = make_app(users, runs, embed_query_prefix="query: ", **CONFIGURED)
    alice = logged_in(app, "alice")
    assert ask(alice).status_code == 200
    built = app.state.pipeline
    assert ask(alice).status_code == 200
    assert app.state.pipeline is built
    app.state.pool.close()
    [expected] = FakeEmbedder(768).embed([f"query: {QUESTION}"])
    assert searches[0] == (URL, QUESTION, expected, "fake-embed")


def test_an_unknown_price_is_null_not_zero(
    users: FakeUserStore, runs: FakeRunStore
) -> None:
    alice = logged_in(make_app(users, runs, pipeline(runs, prices={})), "alice")
    assert ask(alice).json()["cost"] == {
        "usd": None,
        "input_tokens": 10,
        "output_tokens": 5,
    }
    [summary] = alice.get("/api/runs").json()
    assert summary["cost_usd"] is None
    detail = alice.get("/api/runs/1").json()
    assert detail["cost_usd"] is None
    assert detail["usage"][0]["cost_usd"] is None


def test_a_customer_lists_only_their_own_runs_even_with_a_user_parameter(
    app: Any,
) -> None:
    alice, carol = logged_in(app, "alice"), logged_in(app, "carol")
    ask(alice, "first question here")
    ask(carol, "second question here")
    ask(alice, "third question here")
    for path in ("/api/runs", "/api/runs?user=carol"):
        listed = alice.get(path).json()
        assert [r["question"] for r in listed] == [
            "third question here",
            "first question here",
        ]
    assert set(listed[0]) == {
        "id",
        "question",
        "status",
        "created_at",
        "username",
        "cost_usd",
        "unseen",
    }


def test_a_customer_gets_404_for_anothers_run_and_for_a_missing_id(app: Any) -> None:
    ask(logged_in(app, "carol"))
    alice = logged_in(app, "alice")
    others, missing = alice.get("/api/runs/1"), alice.get("/api/runs/99")
    assert others.status_code == missing.status_code == 404
    assert others.json() == missing.json() == {"detail": "Unknown run"}


def test_an_admin_lists_all_runs_and_filters_by_username(app: Any) -> None:
    ask(logged_in(app, "alice"), "first question here")
    ask(logged_in(app, "carol"), "second question here")
    boss = logged_in(app, "boss")
    assert [r["username"] for r in boss.get("/api/runs").json()] == ["carol", "alice"]
    assert [r["id"] for r in boss.get("/api/runs?user=carol").json()] == [2]
    assert boss.get("/api/runs?user=nobody").json() == []
    assert boss.get("/api/runs/1").json()["username"] == "alice"
    assert boss.get("/api/runs/99").status_code == 404
    # Postgres refuses a NUL in a parameter, which would surface as a 500.
    assert boss.get("/api/runs?user=a%00").status_code == 422


def test_a_reviewer_gets_403_on_both_run_routes(app: Any) -> None:
    ask(logged_in(app, "alice"))
    revie = logged_in(app, "revie")
    for path in ("/api/runs", "/api/runs/1", "/api/runs/99"):
        assert revie.get(path).status_code == 403


def test_a_failed_runs_detail_has_no_answer(
    users: FakeUserStore, runs: FakeRunStore
) -> None:
    model = FakeChatModel(replies=["nope", "nope"])
    alice = logged_in(make_app(users, runs, pipeline(runs, model)), "alice")
    assert ask(alice).status_code == 502
    detail = alice.get("/api/runs/1").json()
    assert detail["status"] == "failed"
    assert (detail["answer"], detail["answerable"], detail["citations"]) == (
        None,
        None,
        [],
    )
    assert detail["cost"] == {"usd": 0.00003, "input_tokens": 20, "output_tokens": 10}


def test_an_answer_is_withheld_unless_the_status_is_answered(
    app: Any, runs: FakeRunStore
) -> None:
    alice = logged_in(app, "alice")
    ask(alice)
    run = runs.get(1)
    assert run is not None
    runs.finish(1, "pending_review", run.draft, run.final_answer, ())
    detail = alice.get("/api/runs/1").json()
    assert (detail["answer"], detail["answerable"], detail["citations"]) == (
        None,
        None,
        [],
    )


class BrokenRunStore(FakeRunStore):
    """Every call fails the way a bad ``DATABASE_URL`` does: quoting it."""

    def _fail(self, *args: Any, **kwargs: Any) -> Any:
        raise ValueError(f"cannot parse {URL}")

    start = get = newest = _fail


def test_a_run_store_error_is_500_with_its_text_neither_returned_nor_logged(
    users: FakeUserStore, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    runs = BrokenRunStore(users)
    # The transport re-raises anything unhandled, which a server would log whole.
    alice = logged_in(make_app(users, runs, pipeline(runs)), "alice")
    for response in (ask(alice), alice.get("/api/runs"), alice.get("/api/runs/1")):
        assert response.status_code == 500
        assert response.json() == {"detail": "Internal Server Error"}
    assert "ValueError" in caplog.text
    assert DB_PASSWORD not in caplog.text


def test_run_routes_without_a_database_url_are_503(users: FakeUserStore) -> None:
    alice = logged_in(make_app(users), "alice")
    for path in ("/api/runs", "/api/runs/1"):
        response = alice.get(path)
        assert response.status_code == 503
        assert response.json() == {"detail": "Database not configured"}


def test_the_schema_documents_the_error_statuses(app: Any) -> None:
    paths = app.openapi()["paths"]
    assert {"200", "429", "502", "503"} <= set(paths["/api/ask"]["post"]["responses"])
    assert "503" in paths["/api/runs"]["get"]["responses"]
    assert {"404", "503"} <= set(paths["/api/runs/{run_id}"]["get"]["responses"])


def test_a_pending_review_run_shows_no_answer_to_its_owner(
    users: FakeUserStore, runs: FakeRunStore
) -> None:
    held = Pipeline(
        runs, lambda q: [PASSAGE], FakeChatModel(), PRICES, "test", 60,
        FakeJudge(0.0), 0.5, InMemorySaver(),
    )  # fmt: skip
    alice = logged_in(make_app(users, runs, held), "alice")
    response = ask(alice)
    assert (response.status_code, response.json()) == (
        200,
        {"run_id": 1, "status": "pending_review"},
    )
    assert HeldOut.model_validate(response.json()).status == "pending_review"
    detail = alice.get("/api/runs/1").json()
    assert detail["status"] == "pending_review"
    assert (detail["answer"], detail["answerable"], detail["citations"]) == (
        None,
        None,
        [],
    )


def test_the_openapi_ask_response_lists_the_answer_and_the_held_shapes(
    app: Any,
) -> None:
    ok = app.openapi()["paths"]["/api/ask"]["post"]["responses"]["200"]
    refs = {
        m["$ref"].split("/")[-1]
        for m in ok["content"]["application/json"]["schema"]["anyOf"]
    }
    assert refs == {"AskOut", "HeldOut"}


def outcome(
    runs: FakeRunStore, user_id: int, status: Status, question: str = QUESTION
) -> int:
    """Store a run that ended as ``status``, holding an answer to be withheld."""
    run_id = runs.start(user_id, question, uuid4(), "test", 60)
    runs.finish(run_id, status, {"answer": "d", "citations": []}, {"answer": "f"}, ())
    runs.now += timedelta(minutes=1)
    return run_id


def test_the_unseen_list_holds_only_the_callers_outcomes_newest_first(
    app: Any, runs: FakeRunStore
) -> None:
    ids = [
        outcome(runs, 1, status)
        for status in ("approved", "edited", "rejected", "expired")
    ]
    outcome(runs, 1, "answered")
    outcome(runs, 1, "pending_review")
    outcome(runs, 2, "approved")
    response = logged_in(app, "alice").get("/api/runs?unseen=true")
    assert response.status_code == 200
    assert [r["id"] for r in response.json()] == ids[::-1]
    assert all(r["unseen"] for r in response.json())


def test_an_admin_gets_no_unseen_runs_and_a_reviewer_is_refused(
    app: Any, runs: FakeRunStore
) -> None:
    outcome(runs, 1, "approved")
    boss = logged_in(app, "boss").get("/api/runs?unseen=true")
    assert (boss.status_code, boss.json()) == (200, [])
    assert logged_in(app, "revie").get("/api/runs?unseen=true").status_code == 403
    assert logged_in(app, "boss").get("/api/runs").json() != []


def test_seen_marks_a_run_and_repeating_it_is_204(app: Any, runs: FakeRunStore) -> None:
    run_id = outcome(runs, 1, "rejected")
    alice = logged_in(app, "alice")
    assert alice.get("/api/runs").json()[0]["unseen"] is True
    for _ in range(2):
        assert alice.post(f"/api/runs/{run_id}/seen").status_code == 204
    assert alice.get("/api/runs?unseen=true").json() == []
    assert alice.get("/api/runs").json()[0]["unseen"] is False
    assert alice.get(f"/api/runs/{run_id}").json()["unseen"] is False


def test_seen_on_another_users_or_an_unknown_run_is_404_and_changes_nothing(
    app: Any, runs: FakeRunStore
) -> None:
    run_id = outcome(runs, 1, "approved")
    for name in ("carol", "boss"):
        r = logged_in(app, name).post(f"/api/runs/{run_id}/seen")
        assert (r.status_code, r.json()) == (404, {"detail": "Unknown run"})
    assert logged_in(app, "alice").post("/api/runs/99/seen").status_code == 404
    run = runs.get(run_id)
    assert run is not None and run.seen_at is None


def test_seen_when_logged_out_is_401(app: Any) -> None:
    assert Client(app).post("/api/runs/1/seen").status_code == 401


def test_an_unseen_answered_run_is_not_flagged_unseen(
    app: Any, runs: FakeRunStore
) -> None:
    outcome(runs, 1, "answered")
    assert logged_in(app, "alice").get("/api/runs").json()[0]["unseen"] is False


def test_an_expired_runs_detail_releases_no_answer(
    app: Any, runs: FakeRunStore
) -> None:
    run_id = outcome(runs, 1, "expired")
    body = logged_in(app, "alice").get(f"/api/runs/{run_id}").json()
    assert (body["status"], body["answer"], body["citations"]) == ("expired", None, [])


def test_seen_on_a_held_run_is_204_and_keeps_its_later_outcome_unseen(
    app: Any, runs: FakeRunStore
) -> None:
    run_id = runs.start(1, QUESTION, uuid4(), "test", 60)
    runs.finish(run_id, "pending_review", {"answer": "x", "citations": []}, None, ())
    alice = logged_in(app, "alice")
    assert alice.post(f"/api/runs/{run_id}/seen").status_code == 204
    held = runs.get(run_id)
    assert held is not None and held.seen_at is None
    runs.resolve(run_id, 2, "approve", None, None, "approved", {})
    assert [run.id for run in runs.unseen(1)] == [run_id]


def test_a_run_detail_citation_carries_the_directive_link(app: Any) -> None:
    ask(logged_in(app, "alice"))
    (citation,) = logged_in(app, "alice").get("/api/runs/1").json()["citations"]
    assert citation["source_url"].endswith("/Directive060.pdf")


def test_no_customer_or_admin_response_contains_chunk_text(app: Any) -> None:
    alice = logged_in(app, "alice")
    bodies = [
        ask(alice).text,
        alice.get("/api/runs/1").text,
        alice.get("/api/runs").text,
    ]
    bodies.append(logged_in(app, "boss").get("/api/runs/1").text)
    assert all("chunk_text" not in b for b in bodies)


@pytest.mark.parametrize("directive", [None, "", "  ", "０６０"])
def test_a_citation_without_a_directive_has_no_link(
    app: Any, runs: FakeRunStore, directive: str | None
) -> None:
    run_id = runs.start(1, QUESTION, uuid4(), "test", 60)
    cited = {"quote": "q", "directive": directive, "edition": None, "section": None}
    runs.finish(run_id, "answered", None, {"answer": "a", "citations": [cited]}, ())
    detail = logged_in(app, "alice").get(f"/api/runs/{run_id}").json()
    assert detail["citations"][0]["source_url"] is None


def test_admin_sees_the_sections_search_found(app: Any) -> None:
    ask(logged_in(app, "alice"))
    detail = logged_in(app, "boss").get("/api/runs/1").json()
    assert detail["sections"] == [
        {"directive": PASSAGE.directive, "section": PASSAGE.section}
    ]
    assert "chunk" not in str(detail["sections"])


def test_customer_response_has_no_sections_key(app: Any) -> None:
    alice = logged_in(app, "alice")
    ask(alice)
    assert "sections" not in alice.get("/api/runs/1").json()


def test_other_customers_run_is_not_found(app: Any) -> None:
    ask(logged_in(app, "carol"))
    reply = logged_in(app, "alice").get("/api/runs/1")
    assert reply.status_code == 404
    assert "sections" not in reply.json()
