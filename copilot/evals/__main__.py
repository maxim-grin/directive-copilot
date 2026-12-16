"""Score the pipeline on the question set, or compare two saved runs.

Run as ``python -m copilot.evals``. It calls paid models; ``--compare`` does not.
"""

import argparse
import hashlib
import logging
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from copilot.evals.cases import CaseError, load_cases
from copilot.evals.preflight import (
    PreflightError,
    check_settings,
    check_targets,
    corpus,
    priced,
    read_only_url,
    real_models,
)
from copilot.evals.report import (
    Meta,
    NotComparable,
    check_baseline,
    compare,
    table,
    write,
)
from copilot.evals.runner import Attempt, run_cases
from copilot.llm import get_judge
from copilot.settings import Settings, get_settings
from copilot.usage import load_prices
from copilot.wiring import build_parts

ROOT = Path(__file__).resolve().parent.parent.parent
CASES = ROOT / "evals" / "cases.yaml"
RESULTS = ROOT / "evals" / "results"
# What decides a score besides the case. A change here moves the rates although the
# app is the same, so a comparison has to mention it.
MARKING = (
    ROOT / "copilot" / "evals" / "matching.py",
    ROOT / "copilot" / "evals" / "scoring.py",
    ROOT / "copilot" / "judges" / "llm.py",
)
# Marks every run, whatever judge the app uses, so runs stay comparable.
MARKER = "judge"
# Named one by one: a dump of Settings would save URLs and keys.
SAVED_SETTINGS = (
    "llm_provider",
    "chat_model",
    "judge",
    "judge_model",
    "confidence_threshold",
    "embed_model",
    "embed_model_name",
    "embed_dim",
    "embed_doc_prefix",
    "embed_query_prefix",
    "profile",
)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; return 0 if complete, 1 if incomplete, 2 if not started."""
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s"
    )
    try:
        if args.compare:
            _say(compare(*args.compare))
            return 0
        return _run(args.cases, args.repeat, args.against)
    except (CaseError, PreflightError, NotComparable) as error:
        # One line, also for a YAML error, which spans several.
        sys.stderr.write(f"not started: {' '.join(str(error).split())}\n")
        return 2


def _parser() -> argparse.ArgumentParser:
    """Return the command's arguments."""

    def count(text: str) -> int:
        """Read a whole number of at least 1."""
        if (number := int(text)) < 1:
            raise ValueError
        return number

    parser = argparse.ArgumentParser(prog="python -m copilot.evals")
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument(
        "--repeat", type=count, default=3, help="asks per case; default: 3"
    )
    parser.add_argument(
        "--against", type=Path, metavar="FILE", help="compare with this saved run"
    )
    parser.add_argument(
        "--compare",
        type=Path,
        nargs=2,
        metavar=("OLD", "NEW"),
        help="only compare two saved runs; calls nothing",
    )
    return parser


def _run(cases_path: Path, repeat: int, against: Path | None) -> int:
    """Check everything, ask every case, then save and print the run."""
    cases, digest = load_cases(cases_path)
    if against:
        check_baseline(against, repeat)
    settings = _settings()
    assert settings.database_url and settings.embed_model_name
    assert settings.llm_base_url and settings.llm_api_key
    base_url, key = settings.llm_base_url, settings.llm_api_key.get_secret_value()
    commit, dirty = git_state()
    stored = corpus(settings.database_url, settings.embed_model_name)
    check_targets(cases, stored)
    models = real_models(
        base_url,
        key,
        [settings.chat_model, settings.judge_model, settings.embed_model, MARKER],
    )
    prices = priced(load_prices(), models)
    settings = settings.model_copy(
        update={"database_url": read_only_url(settings.database_url)}
    )
    try:
        parts = build_parts(settings, prices)
        marker = get_judge(settings.model_copy(update={"judge_model": MARKER}), prices)
    except ValueError as error:
        raise PreflightError(str(error)) from None
    try:
        # Now, not after the run: its results would be lost.
        RESULTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=RESULTS):
            pass
    except OSError as error:
        raise PreflightError(f"{RESULTS}: {error.strerror}") from None

    # Before the run: the files may be edited while it goes on.
    marking = hashlib.sha256(b"".join(p.read_bytes() for p in MARKING)).hexdigest()
    started = datetime.now(UTC)
    count = len(cases) * repeat
    _say(f"{len(cases)} cases x {repeat} repeats = {count} questions")
    done = 0

    def progress(attempt: Attempt) -> None:
        """Print one line for a finished attempt."""
        nonlocal done
        done += 1
        passed = {True: "passed", False: "not passed", None: "not scored"}
        cost = "unknown" if attempt.cost_usd is None else f"${attempt.cost_usd:.4f}"
        _say(
            f"[{done}/{count}] {attempt.slug} {attempt.number}/{repeat}"
            f" {attempt.outcome}, {passed[attempt.checks.passed]},"
            f" {cost}, {attempt.latency_s:.1f} s"
        )

    result = run_cases(cases, parts, marker, repeat, progress)
    meta = Meta(
        repeat=repeat,
        started_at=started,
        git_commit=commit,
        git_dirty=dirty,
        cases_sha256=digest,
        marking_sha256=marking,
        models=models,
        settings={name.upper(): getattr(settings, name) for name in SAVED_SETTINGS},
        corpus=stored.documents,
    )
    path = RESULTS / f"{started:%Y%m%dT%H%M%SZ}.json"
    # Saved before anything is printed, which a closed pipe can stop.
    try:
        write(path, result, cases, meta)
    except OSError as error:
        # The table is then all that is left of a paid run.
        _say(f"\n{table(result, cases)}")
        sys.stderr.write(f"not saved: {path}: {error.strerror}\n")
        return 1
    _say(f"\n{table(result, cases)}\n\nsaved to {path}")
    if not result.complete:
        return 1
    if against:
        _say(f"\n{compare(against, path)}")
    return 0


def _settings() -> Settings:
    """Return checked settings; ``PreflightError`` names a bad one, not its value."""
    try:
        settings = get_settings()
    except ValidationError as error:
        names = ", ".join(str(e["loc"][0]).upper() for e in error.errors() if e["loc"])
        raise PreflightError(f"invalid settings: {names}") from None
    check_settings(settings)
    return settings


def git_state() -> tuple[str, bool]:
    """Return the commit checked out and whether the tree differs from it."""

    def git(*args: str) -> str:
        """Return what a git command in this checkout prints."""
        done = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    try:
        return git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    except (OSError, subprocess.CalledProcessError):
        raise PreflightError("git cannot name the commit being measured") from None


def _say(text: str) -> None:
    """Print ``text`` now, also into a pipe."""
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
