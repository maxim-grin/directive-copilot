"""The review queue and decisions over HTTP."""

import json
import logging
from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from urllib.parse import quote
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
from copilot.routes.reviews import _excerpt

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
    calls = [
        ("GET", "/api/reviews"),
        ("GET", "/api/reviews/1"),
        ("POST", "/api/reviews/1"),
    ]
    for method, path in calls:
        kw = {"json": {"decision": "approve"}} if method == "POST" else {}
        assert Client(app).request(method, path, **kw).status_code == 401
        for name, status in (("alice", 403), ("boss", 403)):
            r = logged_in(app, name).request(method, path, **kw)
            assert r.status_code == status, (name, path)
    assert runs.reviews == {}
    run = runs.get(1)
    assert run is not None and run.status == "pending_review"


def queue(client: Client, query: str = "") -> Any:
    return client.get(f"/api/reviews{query}")


def hold(runs: FakeRunStore, count: int) -> list[int]:
    """Park ``count`` draft-only runs in the queue and return their ids."""
    ids = []
    for n in range(count):
        run_id = runs.start(1, f"Question {n}?", uuid4(), "test", 60)
        draft = {"answer": "a" * 300, "citations": [{"chunk_id": 3, "quote": "q"}]}
        runs.finish(run_id, "pending_review", draft, None, ())
        ids.append(run_id)
    return ids


def test_the_queue_pages_oldest_first_with_a_total_and_a_next_cursor(
    app: Any, runs: FakeRunStore
) -> None:
    ids = hold(runs, 5)
    revie = logged_in(app, "revie")
    seen: list[int] = []
    cursor = None
    pages = 0
    while True:
        query = "?limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = queue(revie, query).json()
        assert page["total"] == 5
        assert len(page["items"]) <= 2
        seen += [i["run_id"] for i in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert (seen, pages) == (ids, 3)


def test_a_run_resolved_between_pages_is_not_skipped_or_repeated(
    app: Any, runs: FakeRunStore
) -> None:
    ids = hold(runs, 5)
    revie = logged_in(app, "revie")
    first = queue(revie, "?limit=2").json()
    assert [i["run_id"] for i in first["items"]] == ids[:2]
    runs.resolve(ids[1], 3, "reject", None, None, "rejected", {})
    runs.resolve(ids[2], 3, "reject", None, None, "rejected", {})
    second = queue(revie, f"?limit=2&cursor={first['next_cursor']}").json()
    assert [i["run_id"] for i in second["items"]] == ids[3:]
    assert (second["total"], second["next_cursor"]) == (3, None)


def test_the_last_page_has_no_next_cursor(app: Any, runs: FakeRunStore) -> None:
    hold(runs, 2)
    page = queue(logged_in(app, "revie"), "?limit=2").json()
    assert (len(page["items"]), page["next_cursor"]) == (2, None)


def test_the_default_limit_is_twenty(app: Any, runs: FakeRunStore) -> None:
    hold(runs, 21)
    page = queue(logged_in(app, "revie")).json()
    assert (len(page["items"]), page["total"]) == (20, 21)
    assert page["next_cursor"] is not None


def forged(raw: str) -> str:
    """Return ``raw`` as a url-safe base64 cursor."""
    return urlsafe_b64encode(raw.encode()).decode()


GOOD_STAMP = "2026-01-01T00:00:00+00:00"


@pytest.mark.parametrize(
    "cursor",
    [
        "x",
        "!!!",
        "MQ",
        "",
        forged("not-a-date|5"),
        forged(f"{GOOD_STAMP}|five"),
        forged(f"{GOOD_STAMP}|5|6"),
        forged("2026-01-01T00:00:00|5"),
        forged(f"{GOOD_STAMP}|{2**63}"),
        forged(f"{GOOD_STAMP}| 5 "),
        forged(f"{GOOD_STAMP}|+5"),
        forged(f"{GOOD_STAMP}|\u0665"),
        forged(f"{GOOD_STAMP}|5") + "!",
        "!" + forged(f"{GOOD_STAMP}|5"),
    ],
)
def test_a_malformed_cursor_is_refused_with_422(app: Any, cursor: str) -> None:
    r = queue(logged_in(app, "revie"), f"?cursor={quote(cursor)}")
    assert (r.status_code, r.json()) == (422, {"detail": "Invalid cursor"})


def test_a_well_formed_cursor_is_accepted(app: Any) -> None:
    cursor = forged(f"{GOOD_STAMP}|{2**63 - 1}")
    assert queue(logged_in(app, "revie"), f"?cursor={cursor}").status_code == 200


@pytest.mark.parametrize("limit", [0, -1, 51, "x"])
def test_a_limit_outside_one_to_fifty_is_refused_with_422(app: Any, limit: Any) -> None:
    assert queue(logged_in(app, "revie"), f"?limit={limit}").status_code == 422


def test_a_limit_of_fifty_is_accepted(app: Any) -> None:
    assert queue(logged_in(app, "revie"), "?limit=50").status_code == 200


def test_a_list_item_is_a_summary_with_no_chunk_text(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 999))
    ask(logged_in(app, "alice"))
    page = queue(logged_in(app, "revie")).json()
    assert set(page) == {"items", "total", "next_cursor"}
    (item,) = page["items"]
    assert set(item) == {
        "run_id",
        "question",
        "created_at",
        "grade",
        "citation_count",
        "excerpt",
    }
    assert (item["run_id"], item["question"]) == (1, QUESTION)
    assert (item["citation_count"], item["excerpt"]) == (2, "038 does.")
    assert set(item["grade"]) == {"confidence", "supported", "on_topic", "checks_ok"}
    assert "chunk_text" not in json.dumps(page) and PASSAGE.text not in json.dumps(page)


def test_a_list_excerpt_of_a_long_draft_ends_with_an_ellipsis(
    app: Any, runs: FakeRunStore
) -> None:
    hold(runs, 1)
    (item,) = queue(logged_in(app, "revie")).json()["items"]
    assert item["excerpt"] == "a" * 200 + "\u2026"


@pytest.mark.parametrize("text", ["short", "a " * 100])
def test_an_excerpt_of_200_characters_or_fewer_is_returned_unchanged(text: str) -> None:
    assert _excerpt(text) == text


def test_a_long_excerpt_is_cut_at_a_word_and_ends_with_an_ellipsis() -> None:
    out = _excerpt("requirement " * 30)
    assert out.endswith("requirement\u2026")
    assert len(out) <= 201


def test_an_excerpt_with_one_300_character_word_is_cut_hard_at_200() -> None:
    assert _excerpt("a" * 300) == "a" * 200 + "\u2026"


@pytest.mark.parametrize(
    "text",
    [
        "word " * 60,
        "w\n" * 150,
        "x" * 199 + " " + "y" * 50,
        "x" * 200 + " " + "y" * 50,
    ],
)
def test_an_excerpt_never_exceeds_201_characters(text: str) -> None:
    out = _excerpt(text)
    assert len(out) <= 201
    assert out.endswith("\u2026")


def test_an_excerpt_can_be_cut_at_a_newline() -> None:
    assert _excerpt("lorem\n" * 50).endswith("lorem\u2026")


def test_an_empty_queue_returns_no_items_and_a_zero_total(app: Any) -> None:
    page = queue(logged_in(app, "revie")).json()
    assert page == {"items": [], "total": 0, "next_cursor": None}


def test_an_admin_cannot_list_the_queue(app: Any) -> None:
    assert queue(logged_in(app, "boss")).status_code == 403


def test_resolved_runs_leave_the_queue(app: Any) -> None:
    ask(logged_in(app, "alice"))
    revie = logged_in(app, "revie")
    assert decide(revie, decision="reject").status_code == 200
    assert queue(revie).json()["items"] == []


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
    assert revie.get("/api/reviews/1").status_code == 503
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


def test_the_detail_shows_each_citations_index_source_and_chunk_text(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 999))
    ask(logged_in(app, "alice"))
    item = logged_in(app, "revie").get("/api/reviews/1").json()
    assert item["run_id"] == 1 and item["question"] == QUESTION
    assert item["answer"] == "038 does."
    assert item["citations"] == [
        {**SOURCED, "index": 0, "chunk_id": 7, "quote": QUOTE, "valid": True},
        {**UNSOURCED, "index": 1, "chunk_id": 999, "quote": QUOTE, "valid": False},
    ]
    assert set(item["grade"]) == {"confidence", "supported", "on_topic", "checks_ok"}
    assert item["created_at"]


def test_the_detail_of_an_unknown_run_is_404(app: Any) -> None:
    assert logged_in(app, "revie").get("/api/reviews/99").status_code == 404


def test_the_detail_of_a_resolved_run_is_409(app: Any) -> None:
    ask(logged_in(app, "alice"))
    revie = logged_in(app, "revie")
    assert decide(revie, decision="reject").status_code == 200
    r = revie.get("/api/reviews/1")
    assert (r.status_code, r.json()) == (409, {"detail": "This run cannot be reviewed"})


def test_an_admin_cannot_open_a_detail(app: Any) -> None:
    ask(logged_in(app, "alice"))
    assert logged_in(app, "boss").get("/api/reviews/1").status_code == 403


def test_a_held_draft_without_source_keys_still_opens(
    app: Any, runs: FakeRunStore
) -> None:
    run_id = runs.start(1, QUESTION, uuid4(), "test", 60)
    old = {"answer": "a", "citations": [{"chunk_id": 3, "quote": "q", "valid": True}]}
    runs.finish(run_id, "pending_review", old, None, ())
    item = logged_in(app, "revie").get(f"/api/reviews/{run_id}").json()
    assert item["citations"] == [
        {**UNSOURCED, "index": 0, "chunk_id": 3, "quote": "q", "valid": True}
    ]


KEEP_REFUSED = {"detail": "Keep at least one valid citation from the draft"}


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_keep_with_an_approve_or_reject_is_refused_with_422(
    app: Any, runs: FakeRunStore, decision: str
) -> None:
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision=decision, keep=[0])
    assert r.status_code == 422
    run = runs.get(1)
    assert run is not None and run.status == "pending_review"


def test_an_edit_with_keep_releases_exactly_those_citations(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 999, 7))
    alice = logged_in(app, "alice")
    ask(alice)
    r = decide(logged_in(app, "revie"), decision="edit", edited_answer="Ok.", keep=[2])
    assert (r.status_code, r.json()["status"]) == (200, "edited")
    assert len(alice.get("/api/runs/1").json()["citations"]) == 1


@pytest.mark.parametrize("keep", [[], [0, 0], [5], [-1], [1]])
def test_an_edit_with_an_invalid_keep_is_refused_with_422_and_stays_pending(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver, keep: list[int]
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 999))
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="edit", edited_answer="Ok.", keep=keep)
    assert (r.status_code, r.json()) == (422, KEEP_REFUSED)
    run = runs.get(1)
    assert run is not None and run.status == "pending_review"


@pytest.mark.parametrize("keep", [[True], ["1"], [1.0]])
def test_a_keep_that_is_not_a_json_integer_is_refused_with_422(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver, keep: list[Any]
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 7))
    ask(logged_in(app, "alice"))
    r = decide(logged_in(app, "revie"), decision="edit", edited_answer="Ok.", keep=keep)
    assert r.status_code == 422
    run = runs.get(1)
    assert run is not None and run.status == "pending_review"


def test_a_refused_keep_writes_no_review_row(
    users: FakeUserStore, runs: FakeRunStore, saver: InMemorySaver
) -> None:
    app = make_app(users, runs, holding(runs, saver, 7, 999))
    ask(logged_in(app, "alice"))
    decide(logged_in(app, "revie"), decision="edit", edited_answer="Ok.", keep=[1])
    assert runs.reviews == {}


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
