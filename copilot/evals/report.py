"""Shows a run, saves it and compares two saved runs."""

import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from copilot.evals.cases import Case
from copilot.evals.preflight import Document
from copilot.evals.runner import Attempt, RunResult
from copilot.evals.scoring import Checks, Rate, Scored, totals
from copilot.evals.shape import (
    MAX_SHORT_WORDS,
    first_paragraph,
    jargon_in,
    short_words,
)

VERSION = 1
# Wide enough for the longest summary label.
LABEL_WIDTH = 40
CHECKS = ("search", "quotes", "facts", "correct", "passed")


class NotComparable(Exception):
    """Two runs cannot be compared; the message names the file and why."""


@dataclass(frozen=True)
class Meta:
    """What produced a run. ``settings`` holds no secret, URL or host."""

    repeat: int
    started_at: datetime
    git_commit: str
    git_dirty: bool
    cases_sha256: str
    marking_sha256: str
    models: dict[str, str]
    settings: dict[str, Any]
    corpus: dict[str, Document]


@dataclass(frozen=True)
class SavedCase:
    """What a result file keeps of a case."""

    slug: str
    fingerprint: str
    level: str
    question: str
    missing_source: str | None
    answerable: bool
    off_topic: bool


@dataclass(frozen=True)
class Saved:
    """A result file read back; ``meta`` holds its plain values by name."""

    meta: dict[str, Any]
    cases: dict[str, SavedCase]
    attempts: list[Attempt]


def write(path: Path, result: RunResult, cases: Sequence[Case], meta: Meta) -> None:
    """Save the run as JSON at ``path``, making its folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version": VERSION,
        "complete": result.complete,
        "stopped": result.stopped,
        **asdict(meta),
        "started_at": meta.started_at.isoformat(),
        "totals": {
            name: _totals(group, result.attempts) for name, group in _groups(cases)
        },
        "cases": [
            {name: getattr(case, name) for name in SavedCase.__dataclass_fields__}
            for case in cases
        ],
        "attempts": [asdict(attempt) for attempt in result.attempts],
    }
    # str: a Decimal cost or a date; a float would change the cost. Escaped to
    # ASCII: a model can answer with half a character, which UTF-8 cannot hold.
    text = json.dumps(data, default=str, indent=2)
    path.write_text(text + "\n", encoding="utf-8")


def load(path: Path) -> Saved:
    """Read a result file; raise ``NotComparable`` if it is not one."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] != VERSION:
            raise NotComparable(f"{path}: unknown version {data['version']}")
        return Saved(
            {name: data[name] for name in ("complete", *Meta.__dataclass_fields__)},
            {case["slug"]: SavedCase(**case) for case in data["cases"]},
            [
                Attempt(
                    **entry
                    | {
                        "checks": Checks(**entry["checks"]),
                        "cost_usd": None
                        if entry["cost_usd"] is None
                        else Decimal(entry["cost_usd"]),
                    }
                )
                for entry in data["attempts"]
            ],
        )
    except OSError as error:
        raise NotComparable(f"{path}: {error.strerror}") from None
    except (ValueError, ArithmeticError, KeyError, TypeError) as error:
        raise NotComparable(
            f"{path}: not an eval result: {type(error).__name__}"
        ) from None


def check_baseline(path: Path, repeat: int) -> None:
    """Raise ``NotComparable`` unless a run of ``repeat`` can be compared with it."""
    _check_pair(path, load(path), repeat)


def _check_pair(path: Path, saved: Saved, repeat: int) -> None:
    """Raise ``NotComparable`` for an incomplete run or another repeat count."""
    if not saved.meta["complete"]:
        raise NotComparable(f"{path}: the run is incomplete")
    if saved.meta["repeat"] != repeat:
        raise NotComparable(
            f"{path}: repeat is {saved.meta['repeat']}, the other run's is {repeat}"
        )


def table(result: RunResult, cases: Sequence[Case]) -> str:
    """Return a row per case with its counts, then totals, for each level."""
    parts = []
    if not result.complete:
        reason = result.stopped or "an attempt ended in an error or was not marked"
        parts.append(f"INCOMPLETE: {reason}")
    header = ("case", *CHECKS, "outcome")
    by_slug = {
        case.slug: [a for a in result.attempts if a.slug == case.slug] for case in cases
    }
    rows = {
        slug: (slug, *_counts(attempts).values()) for slug, attempts in by_slug.items()
    }
    widths = [
        max(map(len, column)) for column in zip(header, *rows.values(), strict=True)
    ]
    for name, group in _groups(cases):
        lines = [name]
        if name != "all":
            for row in (header, *(rows[case.slug] for case in group)):
                cells = [
                    cell.ljust(width) for cell, width in zip(row, widths, strict=True)
                ]
                lines.append(f"  {'  '.join(cells)}".rstrip())
        for label, value in _summary(group, result.attempts).items():
            lines.append(f"  {label:<{LABEL_WIDTH}}{value}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def compare(old: Path, new: Path) -> str:
    """Return how two saved runs differ, without a verdict on the difference.

    Raises ``NotComparable`` if either is incomplete or their repeats differ.
    """
    one, two = load(old), load(new)
    _check_pair(old, one, two.meta["repeat"])
    _check_pair(new, two, one.meta["repeat"])
    parts = [
        "\n".join(
            f"{name}: {path} at {saved.meta['git_commit'][:7]}"
            f"{' with uncommitted changes' if saved.meta['git_dirty'] else ''}"
            for name, path, saved in (("old", old, one), ("new", new, two))
        )
    ]
    warnings = [f"WARNING: {line}" for line in _differences(one.meta, two.meta)]
    if warnings:
        parts.append("\n".join(warnings))

    shared = [slug for slug in one.cases if slug in two.cases]
    same = [
        one.cases[slug]
        for slug in shared
        if one.cases[slug].fingerprint == two.cases[slug].fingerprint
    ]
    for name, group in _groups(same):
        before = _summary(group, one.attempts)
        after = _summary(group, two.attempts)
        parts.append(
            "\n".join(
                [
                    f"{name}, {len(group)} unchanged cases",
                    *(
                        f"  {label:<{LABEL_WIDTH}}{value} -> {after[label]}"
                        for label, value in before.items()
                    ),
                ]
            )
        )

    moved = []
    for case in same:
        before, after = (
            _counts([a for a in saved.attempts if a.slug == case.slug])
            for saved in (one, two)
        )
        moved += [
            f"{case.slug}  {check}  {count} -> {after[check]}"
            for check, count in before.items()
            if count != after[check]
        ]
    parts.append("\n".join(["counts that differ:", *(moved or ["none"])]))

    covered = [
        slug
        for slug in shared
        if one.cases[slug].missing_source and not two.cases[slug].missing_source
    ]
    unchanged = {case.slug for case in same}
    notes = {
        "changed": [s for s in shared if s not in unchanged and s not in covered],
        "added": [slug for slug in two.cases if slug not in one.cases],
        "removed": [slug for slug in one.cases if slug not in two.cases],
        "newly covered": [
            f"{slug} (passed "
            f"{_counts([a for a in two.attempts if a.slug == slug])['passed']})"
            for slug in covered
        ],
    }
    listed = [f"{name}: {', '.join(slugs)}" for name, slugs in notes.items() if slugs]
    if listed:
        parts.append("\n".join(listed))
    return "\n\n".join(parts)


def _groups[C: (Case, SavedCase)](cases: Sequence[C]) -> list[tuple[str, list[C]]]:
    """Return the cases of each level present, then all of them."""
    groups: list[tuple[str, list[C]]] = []
    for level in sorted({str(case.level) for case in cases}):
        groups.append((level, [case for case in cases if case.level == level]))
    groups.append(("all", list(cases)))
    return groups


def _results(
    cases: Iterable[Scored], attempts: Iterable[Attempt]
) -> list[tuple[Scored, Attempt]]:
    """Return the attempts at ``cases``, each with its case."""
    by_slug = {case.slug: case for case in cases}
    return [(by_slug[a.slug], a) for a in attempts if a.slug in by_slug]


def _totals(cases: Iterable[Scored], attempts: Iterable[Attempt]) -> dict[str, Any]:
    """Return the rates, outcomes, cost and latency of the attempts at ``cases``.

    ``cost_known_usd`` leaves out attempts whose cost is unknown.
    """
    results = _results(cases, attempts)
    costs = [a.cost_usd for _, a in results if a.cost_usd is not None]
    known = sum(costs, Decimal(0))
    latencies = [a.latency_s for _, a in results if a.outcome != "error"]
    return {
        **asdict(totals([(case, a.outcome, a.checks) for case, a in results])),
        "cost_usd": known if len(costs) == len(results) else None,
        "cost_known_usd": known,
        "median_latency_s": median(latencies) if latencies else None,
    }


def _summary(cases: Iterable[Scored], attempts: Iterable[Attempt]) -> Mapping[str, str]:
    """Return the totals of the attempts at ``cases`` as labelled text."""
    held = _totals(cases, attempts)
    cost, known = held["cost_usd"], held["cost_known_usd"]
    latency = held["median_latency_s"]
    return {
        "answer rate": _rate(held["answers"]),
        "refusal rate": _rate(held["refusals"]),
        "off-topic refusal rate": _rate(held["off_topic"]),
        "coverage": _rate(held["coverage"]),
        "search hit rate": _rate(held["search"]),
        "quote rate": _rate(held["quotes"]),
        "outcomes": _tally(held["outcomes"]),
        "cost": f"unknown, at least ${known:.4f}" if cost is None else f"${cost:.4f}",
        "median latency": "n/a" if latency is None else f"{latency:.1f} s",
        **_shape(cases, attempts),
    }


def _shape(cases: Iterable[Scored], attempts: Iterable[Attempt]) -> dict[str, str]:
    """Return how the first paragraph of answers, and of refusals, reads.

    Held, failed and error attempts are left out. Only reported, never a verdict.
    """
    out: dict[str, str] = {}
    results = _results(cases, attempts)
    for kind, outcome in (("answers", "answered"), ("refusals", "refused")):
        heads = [a.answer for _, a in results if a.outcome == outcome and a.answer]
        out[f"{kind}: short answer over {MAX_SHORT_WORDS} words"] = _rate(
            (sum(short_words(h) > MAX_SHORT_WORDS for h in heads), len(heads))
        )
        out[f"{kind}: jargon in short answer"] = _rate(
            (sum(bool(jargon_in(h)) for h in heads), len(heads))
        )
        if kind == "answers":
            out["answers: has details"] = _rate(
                (sum(first_paragraph(h)[1] for h in heads), len(heads))
            )
    return out


def _rate(rate: Rate) -> str:
    """Return a rate as ``2/3 (67%)``, or ``n/a`` if nothing was counted."""
    hits, count = rate
    return f"{hits}/{count} ({hits / count:.0%})" if count else "n/a"


def _tally(outcomes: Mapping[Any, int]) -> str:
    """Return outcomes as ``answered 2, held 1``, always in the same order."""
    return ", ".join(f"{name} {n}" for name, n in sorted(outcomes.items())) or "n/a"


def _counts(attempts: Sequence[Attempt]) -> dict[str, str]:
    """Return each check of one case as ``2/3``, then its outcomes."""
    counts = {}
    for check in CHECKS:
        if check == "search":
            verdicts = [
                None
                if a.checks.search_total is None
                else a.checks.search_found == a.checks.search_total
                for a in attempts
            ]
        else:
            verdicts = [getattr(a.checks, check) for a in attempts]
        known = [verdict for verdict in verdicts if verdict is not None]
        counts[check] = f"{sum(known)}/{len(known)}" if known else "n/a"
    counts["outcome"] = _tally(Counter(a.outcome for a in attempts))
    return counts


def _differences(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """Return each model, setting and corpus value that differs between runs."""

    def changed(label: str, one: Mapping[str, Any], two: Mapping[str, Any]) -> None:
        """Add a line for every key whose values differ."""
        for key in dict.fromkeys([*one, *two]):
            before, after = one.get(key, "none"), two.get(key, "none")
            if before != after:
                lines.append(f"{label} {key}: {before} -> {after}")

    lines: list[str] = []
    if old["marking_sha256"] != new["marking_sha256"]:
        lines.append("the code that marks answers differs")
    changed("model", old["models"], new["models"])
    changed("setting", old["settings"], new["settings"])
    for directive in dict.fromkeys([*old["corpus"], *new["corpus"]]):
        changed(
            f"directive {directive}",
            old["corpus"].get(directive, {}),
            new["corpus"].get(directive, {}),
        )
    return lines
