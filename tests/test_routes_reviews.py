"""The review queue and decisions over HTTP."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fake_runs import FakeRunStore
from fake_users import FakeUserStore
from langgraph.checkpoint.memory import InMemorySaver
from test_routes_auth import PASSWORD, Client, make_app
from test_routes_runs import (
    PASSAGE,
    PRICES,
    QUESTION,
    URL,
    ask,
    logged_in,
)

from copilot import auth
from copilot.graph import Pipeline
from copilot.judges.fake import FakeJudge
from copilot.llm import FakeChatModel

QUOTE = "Noise limits"
SOURCED = {
    "directive": "060",
    "edition": "2025-03-04",
    "section": "7.10",
    "heading": "Noise",
    "chunk_text": PASSAGE.text,
    "source_url": "https://static.aer.ca/prd/documents/directives/Directive060.pdf",
}
UNSOURCED = dict.fromkeys(SOURCED)
REFUSED = {"detail": "A valid citation is required to release an answer"}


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
        ("rita", "reviewer"),
        ("boss", "admin"),
    ):
        s.create(name, role, auth.hash_password(PASSWORD))  # type: ignore[arg-type]
    return s


@pytest.fixture
def runs(users: FakeUserStore) -> FakeRunStore:
    return FakeRunStore(users)


def reply(*chunk_ids: int) -> str:
    return json.dumps(
        {
            "answer": "038 does.",
            "citations": [{"chunk_id": c, "quote": QUOTE} for c in chunk_ids],
            "answerable": True,
        }
    )


def holding(runs: FakeRunStore, saver: InMemorySaver, *chunk_ids: int) -> Pipeline:
    return Pipeline(
        runs,
        lambda q: [PASSAGE],
        FakeChatModel(replies=[reply(*(chunk_ids or (7,)))]),
        PRICES,
        "test",
        60,
        FakeJudge(0.0),
        0.5,
        saver,
    )


@pytest.fixture
def saver() -> InMemorySaver:
    return InMemorySaver()


@pytest.fixture
def app(users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver) -> Any:
    return make_app(users, runs, holding(runs, saver))


def decide(client: Client, run_id: int = 1, **body: Any) -> Any:
    return client.post(f"/api/reviews/{run_id}", json=body)


def test_a_customer_an_admin_and_a_logged_out_caller_are_refused_on_both_review_routes(
    app: Any, runs: FakeRunStore
) -> None:
    ask(logged_in(app, "alice"))
    calls = [("GET", "/api/reviews"), ("POST", "/api/reviews/1")]
    for method, path in calls:
        kw = {"json": {"decision": "approve"}} if method == "POST" else {}
        assert Client(app).request(method, path, **kw).status_code == 401
        for name, status in (("alice", 403), ("boss", 403)):
            r = logged_in(app, name).request(method, path, **kw)
            assert r.status_code == status, (name, path)
    assert runs.reviews == {}
    run = runs.get(1)
    assert run is not None and run.status == "pending_review"


def test_the_queue_lists_oldest_first_with_each_citations_validity(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 999))
    alice = logged_in(app, "alice")
    # One model reply only: the second ask is a separate pipeline over the same runs.
    ask(alice)
    app2 = make_app(users, runs, holding(runs, saver, 7))
    ask(logged_in(app2, "carol"), "What else limits noise?")
    items = logged_in(app, "revie").get("/api/reviews").json()
    assert [i["run_id"] for i in items] == [1, 2]
    first = items[0]
    assert first["question"] == QUESTION
    assert first["answer"] == "038 does."
    assert first["citations"] == [
        {**SOURCED, "chunk_id": 7, "quote": QUOTE, "valid": True},
        {**UNSOURCED, "chunk_id": 999, "quote": QUOTE, "valid": False},
    ]
    assert set(first["grade"]) == {"confidence", "supported", "on_topic", "checks_ok"}
    assert first["grade"]["confidence"] == 0.0
    assert first["created_at"]


def test_resolved_runs_leave_the_queue(app: Any) -> None:
    ask(logged_in(app, "alice"))
    revie = logged_in(app, "revie")
    assert decide(revie, decision="reject").status_code == 200
    assert revie.get("/api/reviews").json() == []


def test_the_owner_sees_an_approved_and_an_edited_answer_but_not_a_rejected_one(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver))
    alice = logged_in(app, "alice")
    for _ in range(3):
        # Each ask needs a fresh model reply.
        app.state.pipeline = holding(runs, saver)
        ask(alice)
    revie = logged_in(app, "revie")
    r1 = decide(revie, 1, decision="approve")
    r2 = decide(revie, 2, decision="edit", edited_answer="Better.")
    r3 = decide(revie, 3, decision="reject", note="no")
    assert [r.json() for r in (r1, r2, r3)] == [
        {"run_id": 1, "status": "approved"},
        {"run_id": 2, "status": "edited"},
        {"run_id": 3, "status": "rejected"},
    ]
    one, two, three = (alice.get(f"/api/runs/{i}").json() for i in (1, 2, 3))
    assert (one["status"], one["answer"]) == ("approved", "038 does.")
    assert one["citations"][0]["quote"] == QUOTE
    assert (two["status"], two["answer"]) == ("edited", "Better.")
    assert (three["status"], three["answer"], three["citations"]) == (
        "rejected",
        None,
        [],
    )


def test_a_forged_citation_is_dropped_when_a_reviewer_approves(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 999))
    alice = logged_in(app, "alice")
    ask(alice)
    assert decide(logged_in(app, "revie"), decision="approve").status_code == 200
    citations = alice.get("/api/runs/1").json()["citations"]
    assert [c["quote"] for c in citations] == [QUOTE]
    assert citations[0]["section"] == "7.10"


def test_a_pipeline_built_after_a_restart_resumes_the_held_run(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    ask(logged_in(make_app(users, runs, holding(runs, saver)), "alice"))
    fresh = make_app(users, runs, holding(runs, saver))
    assert decide(logged_in(fresh, "revie"), decision="approve").status_code == 200
    run = runs.get(1)
    assert run is not None and run.status == "approved"


def test_resuming_a_run_with_no_checkpoint_is_409_and_leaves_it_unchanged(
    app: Any, runs: FakeRunStore
) -> None:
    run_id = runs.start(1, QUESTION, uuid4(), "test", 60)
    runs.finish(run_id, "pending_review", {"answer": "x", "citations": []}, None, ())
    before = runs.get(run_id)
    response = decide(logged_in(app, "revie"), run_id, decision="approve")
    assert (response.status_code, response.json()) == (
        409,
        {"detail": "This run cannot be reviewed"},
    )
    assert runs.get(run_id) == before
    assert runs.reviews == {}


def test_a_run_resolved_earlier_is_409_with_a_fixed_detail(app: Any) -> None:
    ask(logged_in(app, "alice"))
    revie = logged_in(app, "revie")
    assert decide(revie, decision="approve").status_code == 200
    again = decide(logged_in(app, "rita"), decision="reject")
    assert (again.status_code, again.json()) == (
        409,
        {"detail": "This run cannot be reviewed"},
    )


def test_two_reviewers_at_once_get_one_200_one_409_and_one_review_row(
    app: Any, runs: FakeRunStore
) -> None:
    ask(logged_in(app, "alice"))
    clients = [logged_in(app, "revie"), logged_in(app, "rita")]
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(
            r.status_code
            for r in pool.map(lambda c: decide(c, decision="approve"), clients)
        )
    assert codes == [200, 409]
    assert len(runs.reviews) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "edit"},
        {"decision": "edit", "edited_answer": "   \n"},
        {"decision": "edit", "edited_answer": "x" * 4001},
        {"decision": "approve", "edited_answer": "Better."},
        {"decision": "reject", "edited_answer": "Better."},
        {"decision": "edit", "edited_answer": "bad\x00text"},
        {"decision": "approve", "note": "bad\x00note"},
        {"decision": "maybe"},
        {"decision": "approve", "extra": 1},
    ],
)
def test_an_invalid_decision_is_422_and_the_run_stays_pending_review(
    app: Any, runs: FakeRunStore, body: dict[str, Any]
) -> None:
    ask(logged_in(app, "alice"))
    assert decide(logged_in(app, "revie"), **body).status_code == 422
    run = runs.get(1)
    assert run is not None and run.status == "pending_review"
    assert runs.reviews == {}


def test_an_edit_of_exactly_4000_characters_is_accepted(app: Any) -> None:
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="edit", edited_answer="x" * 4000)
    assert r.status_code == 200


def test_an_unknown_run_is_404(app: Any) -> None:
    r = decide(logged_in(app, "revie"), 99, decision="approve")
    assert r.status_code == 404


def test_review_routes_without_configuration_are_503(users: FakeUserStore) -> None:
    revie = logged_in(make_app(users), "revie")
    assert revie.get("/api/reviews").status_code == 503
    assert decide(revie, decision="approve").status_code == 503


class FailingResolve(FakeRunStore):
    """A store whose write fails the way a driver does: quoting the bound reply."""

    def resolve(self, *args: Any, **kwargs: Any) -> bool:
        raise RuntimeError(f"insert failed, parameters: {args[3]!r} {URL}")


def test_a_database_error_on_review_is_a_bare_500_that_never_quotes_the_reply(
    users: FakeUserStore, saver: InMemorySaver, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    runs = FailingResolve(users)
    app = make_app(users, runs, holding(runs, saver))
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="edit", edited_answer="SECRET REPLY")
    assert (r.status_code, r.json()) == (500, {"detail": "Internal Server Error"})
    assert "SECRET REPLY" not in r.text + caplog.text
    assert "5432" not in caplog.text and "127.0.0.1" not in caplog.text


def test_no_customer_response_contains_the_reviewers_note(
    app: Any, runs: FakeRunStore
) -> None:
    alice = logged_in(app, "alice")
    ask(alice)
    note = "distinctive-reviewer-note-8841"
    assert (
        decide(logged_in(app, "revie"), decision="reject", note=note).status_code == 200
    )
    bodies = [
        alice.get("/api/runs").text,
        alice.get("/api/runs?unseen=true").text,
        alice.get("/api/runs/1").text,
        alice.post("/api/runs/1/seen").text,
    ]
    assert runs.reviews[1]["note"] == note
    assert all(note not in body for body in bodies)


def test_reviewing_an_expired_run_is_409_and_its_checkpoint_stays_at_review(
    app: Any, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    ask(logged_in(app, "alice"))
    runs.now += timedelta(hours=100)
    assert runs.expire_unreviewed(timedelta(hours=72)) == 1
    response = decide(logged_in(app, "revie"), decision="approve")
    assert (response.status_code, response.json()) == (
        409,
        {"detail": "This run cannot be reviewed"},
    )
    config: Any = {"configurable": {"thread_id": str(runs.thread_id(1))}}
    # A fresh pipeline over the same saver sees where the checkpoint waits.
    graph = holding(runs, saver)._graph  # noqa: SLF001
    assert graph.get_state(config).next == ("review",)
    assert runs.reviews == {}
    expired = runs.get(1)
    assert expired is not None and expired.status == "expired"


def test_the_queue_shows_each_citations_source_chunk_text_and_link(app: Any) -> None:
    ask(logged_in(app, "alice"))
    (item,) = logged_in(app, "revie").get("/api/reviews").json()
    assert item["citations"] == [
        {**SOURCED, "chunk_id": 7, "quote": QUOTE, "valid": True}
    ]


def test_a_held_draft_without_source_keys_still_lists(
    app: Any, runs: FakeRunStore
) -> None:
    run_id = runs.start(1, QUESTION, uuid4(), "test", 60)
    old = {"answer": "a", "citations": [{"chunk_id": 3, "quote": "q", "valid": True}]}
    runs.finish(run_id, "pending_review", old, None, ())
    (item,) = logged_in(app, "revie").get("/api/reviews").json()
    assert item["citations"] == [
        {**UNSOURCED, "chunk_id": 3, "quote": "q", "valid": True}
    ]


def test_approving_a_draft_with_no_valid_citation_is_refused_with_422(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 999))
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="approve")
    assert (r.status_code, r.json()) == (422, REFUSED)


def test_editing_a_draft_with_no_valid_citation_is_refused_with_422(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 999))
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="edit", edited_answer="x")
    assert (r.status_code, r.json()) == (422, REFUSED)


def test_rejecting_a_draft_with_no_valid_citation_succeeds(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 999))
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="reject")
    assert (r.status_code, r.json()["status"]) == (200, "rejected")


def test_a_refused_approval_leaves_the_run_pending_review(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 999))
    ask(logged_in(app, "alice"))
    assert decide(logged_in(app, "revie"), decision="approve").status_code == 422
    run = runs.get(1)
    assert run is not None and run.status == "pending_review"
    assert run.final_answer is None and runs.reviews == {}


def test_approving_a_resolved_invalid_only_run_is_409_not_422(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 999))
    ask(logged_in(app, "alice"))
    revie = logged_in(app, "revie")
    assert decide(revie, decision="reject").status_code == 200
    assert decide(revie, decision="approve").status_code == 409


def test_approving_a_legacy_draft_with_no_valid_key_is_422(
    app: Any, runs: FakeRunStore
) -> None:
    ask(logged_in(app, "alice"))  # a real checkpoint, then an old-shaped draft
    old = {"answer": "a", "citations": [{"chunk_id": 3, "quote": "q"}]}
    runs.finish(1, "pending_review", old, None, ())
    r = decide(logged_in(app, "revie"), decision="approve")
    assert (r.status_code, r.json()) == (422, REFUSED)


def test_a_422_for_a_bad_body_keeps_the_list_shaped_detail(app: Any) -> None:
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="edit")
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)


@pytest.mark.parametrize(
    "body", [{"decision": "approve"}, {"decision": "edit", "edited_answer": "ok"}]
)
def test_chunk_text_never_reaches_a_customer_for_a_held_or_resolved_run(
    app: Any, runs: FakeRunStore, body: Any
) -> None:
    alice = logged_in(app, "alice")
    held_body = ask(alice).text
    run = runs.get(1)
    assert run is not None and run.draft is not None
    assert PASSAGE.text in json.dumps(run.draft)
    assert decide(logged_in(app, "revie"), **body).status_code == 200
    seen = [held_body, alice.get("/api/runs/1").text, alice.get("/api/runs").text]
    assert not any("chunk_text" in t or PASSAGE.text in t for t in seen)
