"""Password hashing and session tokens."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from copilot import auth

SECRET = "s" * 32


def test_correct_password_verifies_and_a_wrong_one_does_not() -> None:
    hashed = auth.hash_password("correct horse battery")
    assert hashed.startswith("$argon2")
    assert auth.verify_password("correct horse battery", hashed)
    assert not auth.verify_password("wrong", hashed)


def test_verifying_against_no_hash_is_false_and_still_runs_a_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def counting_verify(password: str, hash: str) -> bool:
        calls.append(password)
        return False

    monkeypatch.setattr(auth._hasher, "verify", counting_verify)
    assert auth.verify_password("x", None) is False
    assert len(calls) == 1


def test_generated_passwords_are_16_characters_and_differ() -> None:
    first, second = auth.generate_password(), auth.generate_password()
    assert len(first) == len(second) == 16
    assert first != second


def test_token_round_trips_the_user_id() -> None:
    assert auth.read_token(auth.issue_token(7, SECRET), SECRET) == 7


def test_expired_token_is_rejected() -> None:
    old = datetime.now(UTC) - timedelta(hours=9)
    assert auth.read_token(auth.issue_token(7, SECRET, now=old), SECRET) is None


def test_token_signed_with_another_secret_is_rejected() -> None:
    assert auth.read_token(auth.issue_token(7, "o" * 32), SECRET) is None


def test_token_with_algorithm_none_is_rejected() -> None:
    exp = datetime.now(UTC) + timedelta(hours=1)
    token = jwt.encode({"sub": "7", "exp": exp}, "", algorithm="none")
    assert auth.read_token(token, SECRET) is None


def test_garbage_and_non_numeric_subjects_are_rejected() -> None:
    exp = datetime.now(UTC) + timedelta(hours=1)
    signed = jwt.encode({"sub": "abc", "exp": exp}, SECRET, algorithm="HS256")
    assert auth.read_token("", SECRET) is None
    assert auth.read_token("a.b.c", SECRET) is None
    assert auth.read_token(signed, SECRET) is None
