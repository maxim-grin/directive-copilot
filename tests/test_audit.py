import subprocess
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tools import audit
from tools.audit import load_ignores, npm_blocking, npm_report_failed

TODAY = date(2026, 12, 7)
GHSA = "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "audit-ignores.yaml"
    path.write_text(text)
    return path


def npm_report(severity: str, url: str = GHSA) -> dict[str, Any]:
    return {
        "metadata": {},
        "vulnerabilities": {
            "left-pad": {
                "severity": severity,
                "via": ["other-pkg", {"url": url, "severity": severity}],
            }
        },
    }


def test_an_ignore_with_a_blank_reason_is_rejected(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "python:\n  - {id: PYSEC-1, reason: '  ', expires: 2027-01-01}\nnpm: []\n",
    )
    with pytest.raises(ValueError, match="PYSEC-1"):
        load_ignores(path, today=TODAY)


def test_an_ignore_with_no_reason_is_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, "python:\n  - {id: PYSEC-1, expires: 2027-01-01}\nnpm: []\n")
    with pytest.raises(ValueError, match="PYSEC-1"):
        load_ignores(path, today=TODAY)


def test_a_malformed_ignore_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        load_ignores(write(tmp_path, "- just\n- a list\n"), today=TODAY)


def test_ignore_ids_are_returned_per_ecosystem(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "python:\n  - {id: PYSEC-1, reason: why, expires: 2026-12-07}\n"
        "npm:\n  - {id: GHSA-aaaa-bbbb-cccc, reason: why, expires: '2027-01-01'}\n",
    )
    assert load_ignores(path, today=TODAY) == {
        "python": ["PYSEC-1"],
        "npm": ["GHSA-aaaa-bbbb-cccc"],
        "models": [],
    }


def test_an_expired_ignore_is_rejected(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "python:\n  - {id: PYSEC-1, reason: why, expires: 2026-12-06}\nnpm: []\n",
    )
    with pytest.raises(ValueError, match="PYSEC-1"):
        load_ignores(path, today=TODAY)


def test_an_ignore_without_an_expiry_is_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, "python:\n  - {id: PYSEC-1, reason: why}\nnpm: []\n")
    with pytest.raises(ValueError, match="PYSEC-1"):
        load_ignores(path, today=TODAY)


def test_an_npm_error_report_fails_closed() -> None:
    assert npm_report_failed({"error": {"code": "ENOTFOUND"}})


def test_an_npm_report_without_metadata_fails_closed() -> None:
    assert npm_report_failed({"vulnerabilities": {}})
    assert not npm_report_failed({"vulnerabilities": {}, "metadata": {}})


def test_a_high_npm_finding_blocks() -> None:
    assert npm_blocking(npm_report("high"), set()) == ["left-pad"]


def test_a_critical_npm_finding_blocks() -> None:
    assert npm_blocking(npm_report("critical"), set()) == ["left-pad"]


def test_a_moderate_npm_finding_does_not_block() -> None:
    assert npm_blocking(npm_report("moderate"), set()) == []


def test_an_ignored_npm_advisory_does_not_block() -> None:
    assert npm_blocking(npm_report("high"), {"GHSA-aaaa-bbbb-cccc"}) == []


def test_model_ignore_ids_are_returned_under_models(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "models:\n  - {id: PICKLE-001, reason: why, expires: 2026-12-07}\n",
    )
    assert load_ignores(path, today=TODAY) == {
        "python": [],
        "npm": [],
        "models": ["PICKLE-001"],
    }


def test_a_models_ignore_without_a_reason_is_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, "models:\n  - {id: PICKLE-001, expires: 2027-01-01}\n")
    with pytest.raises(ValueError, match="PICKLE-001"):
        load_ignores(path, today=TODAY)


def test_an_expired_models_ignore_is_rejected(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "models:\n  - {id: PICKLE-001, reason: why, expires: 2026-12-06}\n",
    )
    with pytest.raises(ValueError, match="PICKLE-001.*expired"):
        load_ignores(path, today=TODAY)


@pytest.mark.parametrize(
    "entry", ["just-a-string", "{reason: why, expires: 2027-01-01}"]
)
def test_a_malformed_models_entry_is_rejected(tmp_path: Path, entry: str) -> None:
    with pytest.raises(ValueError, match="malformed models entry"):
        load_ignores(write(tmp_path, f"models:\n  - {entry}\n"), today=TODAY)


def test_a_file_without_a_models_key_has_no_model_ignores(tmp_path: Path) -> None:
    path = write(tmp_path, "python: []\nnpm: []\n")
    assert load_ignores(path, today=TODAY)["models"] == []


def test_a_null_models_key_has_no_model_ignores(tmp_path: Path) -> None:
    path = write(tmp_path, "python: []\nnpm: []\nmodels:\n")
    assert load_ignores(path, today=TODAY)["models"] == []


def test_a_python_ignore_error_still_names_the_entry(tmp_path: Path) -> None:
    path = write(tmp_path, "python:\n  - {id: PYSEC-1, expires: 2027-01-01}\n")
    with pytest.raises(ValueError, match="PYSEC-1"):
        load_ignores(path, today=TODAY)


def test_the_python_audit_exports_every_dependency_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The export includes non-default groups so the scan group is audited."""
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record the command and fail the export so nothing else runs."""
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "", "stop")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert audit._audit_python([]) is False
    assert "--all-groups" in seen[0]
