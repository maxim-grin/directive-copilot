"""Dependency audit: pip-audit over the locked Python set, npm audit for web.

`load_ignores`, `npm_blocking` and `npm_report_failed` are pure so they can be
unit tested; `main()` shells out and needs the network.
"""

import json
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import yaml

IGNORES_PATH = Path(__file__).resolve().parent.parent / "audit-ignores.yaml"
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
BLOCKING_SEVERITIES = {"high", "critical"}


def load_ignores(path: Path, today: date | None = None) -> dict[str, list[str]]:
    """Return ignored ids per kind ("python", "npm", "models").

    A models id is a ModelAudit rule_code.

    Raises ValueError naming the entry when a reason is blank or missing, or
    `expires` is missing, not an ISO date, or before today; and for a file
    that is not a mapping of lists of entries.
    """
    today = today or date.today()
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(
            f"{path}: expected a mapping with python, npm and models lists"
        )
    result: dict[str, list[str]] = {}
    for eco in ("python", "npm", "models"):
        entries = data.get(eco) or []
        if not isinstance(entries, list):
            raise ValueError(f"{path}: {eco} must be a list")
        ids: list[str] = []
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("id"):
                raise ValueError(f"{path}: malformed {eco} entry: {entry!r}")
            name = str(entry["id"])
            reason = entry.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"ignore {name}: a reason is required")
            expires = entry.get("expires")
            try:
                # YAML parses an unquoted date to a date; a quoted one is a str.
                expiry = (
                    expires
                    if isinstance(expires, date)
                    else date.fromisoformat(str(expires))
                )
            except ValueError:
                raise ValueError(f"ignore {name}: expires must be YYYY-MM-DD") from None
            if expiry < today:
                raise ValueError(f"ignore {name}: expired on {expiry}")
            ids.append(name)
        result[eco] = ids
    return result


def npm_report_failed(report: dict[str, Any]) -> bool:
    """True when the report is not a real scan (error, or missing keys)."""
    return (
        "error" in report or "vulnerabilities" not in report or "metadata" not in report
    )


def npm_blocking(report: dict[str, Any], ignored: set[str]) -> list[str]:
    """Names of high or critical packages with an advisory not in `ignored`.

    A package whose `via` lists only other package names has no advisory of
    its own to ignore, so it blocks.
    """
    blocking = []
    for name, vuln in report.get("vulnerabilities", {}).items():
        if vuln.get("severity") not in BLOCKING_SEVERITIES:
            continue
        ids = [
            str(v.get("url", "")).rsplit("/", 1)[-1]
            for v in vuln.get("via", [])
            if isinstance(v, dict)
        ]
        if not ids or any(i not in ignored for i in ids):
            blocking.append(name)
    return blocking


def _audit_python(ignored: list[str]) -> bool:
    """Run pip-audit over the exported lock; True when clean."""
    export = subprocess.run(
        [
            "uv",
            "export",
            "--locked",
            "--no-emit-project",
            "--no-hashes",
            "--all-groups",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if export.returncode != 0:
        print(export.stderr)  # noqa: T201
        return False
    # pip-audit 2.10 rejects `-r -` (stdin) as an invalid requirements input.
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "requirements.txt"
        req.write_text(export.stdout)
        cmd = ["pip-audit", "-r", str(req), "--no-deps", "--disable-pip"]
        for vuln_id in ignored:
            cmd += ["--ignore-vuln", vuln_id]
        return subprocess.run(cmd, check=False).returncode == 0


def _audit_npm(ignored: set[str]) -> bool:
    """Run npm audit in web/; True when nothing blocking. Failures are not passes."""
    proc = subprocess.run(
        ["npm", "audit", "--omit=dev", "--json"],
        cwd=WEB_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"npm audit gave unparseable output: {proc.stderr or proc.stdout}")  # noqa: T201
        return False
    if not isinstance(report, dict) or npm_report_failed(report):
        print(f"npm audit did not complete a scan: {proc.stdout[:500]}")  # noqa: T201
        return False
    blocking = npm_blocking(report, ignored)
    for name in blocking:
        print(f"npm: {name} has a high or critical advisory")  # noqa: T201
    return not blocking


def main() -> int:
    """Run both audits; return 0 only if both pass."""
    try:
        ignores = load_ignores(IGNORES_PATH)
    except ValueError as err:
        print(err)  # noqa: T201
        return 1
    python_ok = _audit_python(ignores["python"])
    npm_ok = _audit_npm(set(ignores["npm"]))
    return 0 if python_ok and npm_ok else 1


if __name__ == "__main__":
    sys.exit(main())
