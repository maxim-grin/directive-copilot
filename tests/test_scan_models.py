import hashlib
import http.client
import io
import json
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from tools import scan_models
from tools.scan_models import (
    Pin,
    blob_url,
    drift,
    load_pin,
    parse_homelab_digest,
    report_blocking,
    report_unusable,
    sha256_of,
)

MANIFEST = "sha256:0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f"
WEIGHTS = "sha256:970aa74c0a90ef7482477cf803618e776e173c007bf957f635f1015bfcfef0e6"


def _write(tmp_path: Path, body: str) -> Path:
    """Write a pins file and return its path."""
    path = tmp_path / "pins.yaml"
    path.write_text(body)
    return path


def _entry(**over: str) -> str:
    """Return a pins file body with one embed entry, fields overridable."""
    fields = {
        "tag": "nomic-embed-text:v1.5",
        "registry_repo": "library/nomic-embed-text",
        "manifest_digest": MANIFEST,
        "weights_digest": WEIGHTS,
    } | over
    return "embed:\n" + "".join(f"  {k}: {v}\n" for k, v in fields.items())


def test_the_embed_pin_loads_with_both_digests() -> None:
    """The checked-in pin file yields the embed pin."""
    pin = load_pin("embed")
    assert pin == Pin(
        "embed",
        "nomic-embed-text:v1.5",
        "library/nomic-embed-text",
        MANIFEST,
        WEIGHTS,
    )


@pytest.mark.parametrize(
    "bad",
    [
        "sha256:abc",
        WEIGHTS + "0",
        WEIGHTS + "x",
        WEIGHTS[:-1],
        "x" + WEIGHTS,
        "sha256:" + WEIGHTS[7:].upper(),
    ],
)
def test_a_pin_with_a_malformed_digest_is_rejected(tmp_path: Path, bad: str) -> None:
    """A digest that is not exactly sha256 plus 64 lowercase hex names its field."""
    path = _write(tmp_path, _entry(weights_digest=bad))
    with pytest.raises(ValueError, match="weights_digest"):
        load_pin("embed", path)


def test_a_non_string_digest_is_rejected(tmp_path: Path) -> None:
    """An unquoted YAML number as a digest names its field."""
    path = _write(tmp_path, _entry(manifest_digest="12345"))
    with pytest.raises(ValueError, match="manifest_digest"):
        load_pin("embed", path)


@pytest.mark.parametrize(
    "body",
    ["- embed\n", "just text\n", "42\n", "", "other:\n  tag: x\n", "embed: oops\n"],
)
def test_a_pins_file_without_a_usable_embed_mapping_is_rejected(
    tmp_path: Path, body: str
) -> None:
    """A non-mapping top level, empty file, unknown name or non-mapping entry fails."""
    with pytest.raises(ValueError, match="embed"):
        load_pin("embed", _write(tmp_path, body))


@pytest.mark.parametrize(
    "bad",
    [
        "../x",
        "library/../x",
        "evil.com/x?",
        "has space",
        "https://x",
        "..",
        ".",
        "a/./b",
        "a/../b",
        "/a",
        "a/",
        "a//b",
    ],
)
def test_a_registry_repo_that_is_not_a_plain_path_is_rejected(
    tmp_path: Path, bad: str
) -> None:
    """A repo that could redirect the blob URL names its field."""
    path = _write(tmp_path, _entry(registry_repo=f"'{bad}'"))
    with pytest.raises(ValueError, match="registry_repo"):
        load_pin("embed", path)


def test_a_pin_missing_a_field_is_rejected(tmp_path: Path) -> None:
    """A missing key and a non-string value both name the field."""
    body = _entry().replace("  tag: nomic-embed-text:v1.5\n", "")
    with pytest.raises(ValueError, match="tag"):
        load_pin("embed", _write(tmp_path, body))
    with pytest.raises(ValueError, match="registry_repo"):
        load_pin("embed", _write(tmp_path, _entry(registry_repo="12")))


def test_the_blob_url_is_built_from_the_repo_and_weights_digest() -> None:
    """The URL is the registry blob path for the weights digest."""
    assert blob_url(load_pin("embed")) == (
        "https://registry.ollama.ai/v2/library/nomic-embed-text/blobs/" + WEIGHTS
    )


def _report(*issues: object, **over: object) -> dict[str, object]:
    """Return a clean-shaped report (success true, as the real tool sets it)."""
    return {
        "issues": list(issues),
        "has_errors": False,
        "incomplete_coverage": False,
        "success": True,
        "files_scanned": 1,
        **over,
    }


def _issue(severity: object = "critical", rule: object = "S201") -> dict[str, object]:
    """Return one issue; None for severity or rule omits the key."""
    issue: dict[str, object] = {"message": "bad"}
    if severity is not None:
        issue["severity"] = severity
    if rule is not None:
        issue["rule_code"] = rule
    return issue


def test_sha256_of_a_file_matches_the_known_digest(tmp_path: Path) -> None:
    """The digest of b'abc' is the well-known sha256 test vector."""
    path = tmp_path / "blob"
    path.write_bytes(b"abc")
    assert sha256_of(path) == (
        "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_a_critical_issue_blocks() -> None:
    """A critical issue returns its rule code."""
    assert report_blocking(_report(_issue("critical", "S201")), set()) == ["S201"]


def test_a_warning_issue_blocks() -> None:
    """A warning issue returns its rule code."""
    assert report_blocking(_report(_issue("warning", "S301")), set()) == ["S301"]


def test_an_info_or_debug_issue_does_not_block() -> None:
    """Info and debug issues alone leave nothing blocking."""
    report = _report(_issue("info", "S1"), _issue("debug", "S2"))
    assert report_blocking(report, set()) == []


def test_an_info_issue_does_not_hide_a_critical_one() -> None:
    """Only the critical rule code is returned beside an info issue."""
    report = _report(_issue("info", "S1"), _issue("critical", "S201"))
    assert report_blocking(report, set()) == ["S201"]


def test_success_true_does_not_hide_a_finding() -> None:
    """A report saying success with a critical issue still blocks."""
    report = _report(_issue(), success=True)
    assert report_blocking(report, set()) == ["S201"]
    assert report_unusable(report) is False


def test_a_waived_rule_code_does_not_block() -> None:
    """A waived code is dropped, an unwaived one still blocks."""
    report = _report(_issue("critical", "S201"), _issue("warning", "S301"))
    assert report_blocking(report, {"S201"}) == ["S301"]
    assert report_blocking(report, {"S201", "S301"}) == []


@pytest.mark.parametrize("severity", ["unknown", "CRITICAL", "Info", "", None, 3])
def test_an_unknown_severity_blocks(severity: object) -> None:
    """Anything but exactly debug or info blocks, including odd casing."""
    assert report_blocking(_report(_issue(severity, "S9")), set()) == ["S9"]


def test_an_issue_without_a_rule_code_blocks_and_cannot_be_waived() -> None:
    """A missing rule code yields a placeholder that no waiver matches."""
    got = report_blocking(_report(_issue("critical", None)), {"S201", ""})
    assert len(got) == 1
    assert got[0] not in {"S201", ""}


def test_a_non_dict_issue_blocks_instead_of_raising() -> None:
    """A malformed issue entry is treated as blocking."""
    assert len(report_blocking(_report("oops"), set())) == 1


def test_repeated_rule_codes_are_listed_once() -> None:
    """Duplicates collapse, keeping first-seen order."""
    report = _report(
        _issue("critical", "B"), _issue("critical", "A"), _issue("warning", "B")
    )
    assert report_blocking(report, set()) == ["B", "A"]


@pytest.mark.parametrize(
    "report",
    [
        None,
        [],
        "x",
        {},
        {**_report(), "issues": None},
        {**_report(), "issues": {}},
        _report("oops"),
    ],
)
def test_a_report_without_an_issues_list_is_unusable(report: object) -> None:
    """A non-dict, a missing or non-list issues, or a non-dict issue is unusable."""
    assert report_unusable(report) is True


@pytest.mark.parametrize("over", [{"has_errors": True}, {"incomplete_coverage": True}])
def test_a_report_with_errors_or_incomplete_coverage_is_unusable(
    over: dict[str, object],
) -> None:
    """Either flag alone makes the report unusable."""
    assert report_unusable(_report(**over)) is True


@pytest.mark.parametrize("value", ["absent", 0, None, True, "1", 1.0, -1])
def test_a_report_that_scanned_no_files_is_unusable(value: object) -> None:
    """files_scanned must be an int of at least 1; anything else scanned nothing."""
    report = _report()
    if value == "absent":
        del report["files_scanned"]
    else:
        report["files_scanned"] = value
    assert report_unusable(report) is True


def test_a_clean_report_is_usable() -> None:
    """An empty issues list with both flags false is usable."""
    assert report_unusable(_report()) is False


DEPLOY = f"""\
        env:
          - name: OTHER_DIGEST
            value: sha256:{"a" * 64}
          - name: EXPECTED_WEIGHTS_DIGEST
            value: {WEIGHTS}
          - name: NEXT
            value: x
"""


def test_the_homelab_digest_is_read_from_the_deployment_text() -> None:
    """The digest after EXPECTED_WEIGHTS_DIGEST is returned, not another variable's."""
    assert parse_homelab_digest(DEPLOY) == WEIGHTS
    flat = f"- name: EXPECTED_WEIGHTS_DIGEST\n  value:   {WEIGHTS}  \n"
    assert parse_homelab_digest(flat) == WEIGHTS


@pytest.mark.parametrize(
    "text",
    [
        "",
        "nothing here",
        f"- name: OTHER\n  value: {WEIGHTS}\n",
        "- name: EXPECTED_WEIGHTS_DIGEST\n  value: sha256:abc\n",
        f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: {WEIGHTS.upper()}\n",
        f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: {WEIGHTS}00\n",
        f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: md5:{'a' * 64}\n",
        f"- name: EXPECTED_WEIGHTS_DIGEST\n- name: OTHER\n  value: {WEIGHTS}\n",
    ],
)
def test_a_missing_or_malformed_homelab_digest_is_none(text: str) -> None:
    """Absent, wrong-variable, short, uppercase or overlong digests are None."""
    assert parse_homelab_digest(text) is None


def test_drift_is_none_when_the_digests_match() -> None:
    """An exact match is no drift."""
    assert drift(load_pin("embed"), DEPLOY) is None


def test_drift_names_both_values_when_they_differ() -> None:
    """The error sentence carries the pinned and the homelab digest."""
    other = "sha256:" + "b" * 64
    text = f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: {other}\n"
    msg = drift(load_pin("embed"), text)
    assert msg is not None
    assert WEIGHTS in msg
    assert other in msg


def test_drift_says_so_when_the_homelab_value_is_missing() -> None:
    """A missing homelab digest is an error naming the pinned value."""
    msg = drift(load_pin("embed"), "nothing")
    assert msg is not None
    assert WEIGHTS in msg
    assert "missing or malformed" in msg


@pytest.mark.parametrize("flag", ["has_errors", "incomplete_coverage"])
@pytest.mark.parametrize("value", ["absent", None, 0, 1, "false", "yes", True])
def test_a_flag_that_is_not_exactly_false_makes_the_report_unusable(
    flag: str, value: object
) -> None:
    """Absent, null, truthy or non-bool flags fail closed, so a renamed flag is loud."""
    report = _report()
    if value == "absent":
        del report[flag]
    else:
        report[flag] = value
    assert report_unusable(report) is True


@pytest.mark.parametrize("report", [None, [], "x", 3])
def test_a_non_dict_report_blocks_with_the_placeholder(report: object) -> None:
    """A report that is not a dict yields the unwaivable placeholder."""
    assert report_blocking(report, {"S201"}) == ["<no rule code>"]


def test_a_report_with_non_list_issues_blocks_with_the_placeholder() -> None:
    """Issues that are not a list yield the unwaivable placeholder."""
    assert report_blocking({"issues": None}, set()) == ["<no rule code>"]
    assert report_blocking({"issues": {}}, set()) == ["<no rule code>"]


@pytest.mark.parametrize("rule", [["S201"], 201, {"a": 1}])
def test_a_non_string_rule_code_blocks_and_cannot_be_waived(rule: object) -> None:
    """A list, int or dict rule code neither raises nor matches a waiver."""
    got = report_blocking(_report(_issue("critical", rule)), {"S201", "201"})
    assert got == ["<no rule code>"]


def test_a_list_severity_blocks_instead_of_raising() -> None:
    """An unhashable severity is still an unknown severity."""
    assert report_blocking(_report(_issue(["info"], "S9")), set()) == ["S9"]


def test_sha256_of_an_empty_file_is_the_empty_digest(tmp_path: Path) -> None:
    """An empty file hashes to the well-known empty-input digest."""
    path = tmp_path / "empty"
    path.write_bytes(b"")
    assert sha256_of(path) == (
        "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )


def test_sha256_of_a_file_over_one_mebibyte_matches_hashlib(tmp_path: Path) -> None:
    """Chunked reading gives the same digest as hashing all bytes at once."""
    data = bytes(range(256)) * (5 * 1024 * 1024 // 256 + 3)
    path = tmp_path / "big"
    path.write_bytes(data)
    assert sha256_of(path) == "sha256:" + hashlib.sha256(data).hexdigest()


def test_sha256_of_a_missing_path_raises(tmp_path: Path) -> None:
    """A missing file raises FileNotFoundError rather than hashing nothing."""
    with pytest.raises(FileNotFoundError):
        sha256_of(tmp_path / "nope")


_ENTRY = f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: {WEIGHTS}\n"
_OTHER = "sha256:" + "b" * 64


@pytest.mark.parametrize(
    "text",
    [
        _ENTRY + _ENTRY,
        _ENTRY + f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: {_OTHER}\n",
        f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: {_OTHER}\n" + _ENTRY,
        _ENTRY + "- name: EXPECTED_WEIGHTS_DIGEST\n  value: nope\n",
        "- name: EXPECTED_WEIGHTS_DIGEST\n  value: nope\n" + _ENTRY,
        _ENTRY + "- name: EXPECTED_WEIGHTS_DIGEST\n",
    ],
)
def test_a_duplicated_digest_entry_is_none(text: str) -> None:
    """Kubernetes applies the last duplicate, so any duplicate is refused."""
    assert parse_homelab_digest(text) is None


def test_exactly_one_digest_entry_still_parses() -> None:
    """A single valid entry among other variables parses."""
    assert (
        parse_homelab_digest("env:\n  " + _ENTRY.replace("\n  ", "\n    ")) == WEIGHTS
    )


@pytest.mark.parametrize(
    "text",
    [
        _ENTRY.replace("\n", "\r\n"),
        f'- name: EXPECTED_WEIGHTS_DIGEST\n  value: "{WEIGHTS}"\n',
        f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: '{WEIGHTS}'\n",
    ],
)
def test_crlf_or_quoted_homelab_values_are_none(text: str) -> None:
    """Forms the parser does not read fail closed."""
    assert parse_homelab_digest(text) is None


# --- main and its seams (no network, no real modelaudit) ----------------------

HEX = WEIGHTS.removeprefix("sha256:")
GOOD_HOMELAB = f"- name: EXPECTED_WEIGHTS_DIGEST\n  value: {WEIGHTS}\n"
CLEAN = {
    "issues": [],
    "has_errors": False,
    "incomplete_coverage": False,
    "success": True,
    "files_scanned": 1,
    "bytes_scanned": 7,
}
CRITICAL = {
    "message": "os.system call",
    "severity": "critical",
    "rule_code": "S201",
}


class Env:
    """Patched seams for main: records calls, serves a canned report."""

    def __init__(self, tmp_path: Path, mp: pytest.MonkeyPatch) -> None:
        """Wire fakes into scan_models and point it at tmp_path."""
        self.blob_dir = tmp_path / "blobs"
        self.blob_dir.mkdir()
        self.downloads: list[str] = []
        self.runs: list[dict[str, Any]] = []
        self.content = b"weights"
        self.report: Any = CLEAN
        self.exit_code = 0
        self.homelab: str | Exception = GOOD_HOMELAB
        self.ignores = tmp_path / "ignores.yaml"
        self.ignores.write_text("python: []\nnpm: []\nmodels: []\n")
        pins = tmp_path / "pins.yaml"
        pins.write_text(
            "embed:\n  tag: t:v1\n  registry_repo: library/t\n"
            f"  manifest_digest: {MANIFEST}\n"
            f"  weights_digest: sha256:{hashlib.sha256(b'weights').hexdigest()}\n"
        )
        mp.setenv("MODEL_BLOB_DIR", str(self.blob_dir))
        mp.setattr(scan_models, "PINS_PATH", pins)
        mp.setattr(scan_models, "IGNORES_PATH", self.ignores)
        mp.setattr(scan_models, "fetch_text", self._fetch)
        mp.setattr(scan_models, "download_blob", self._download)
        mp.setattr(scan_models, "modelaudit_version", lambda: "0.2.59")
        mp.setattr(subprocess, "run", self._run)
        self.digest = hashlib.sha256(b"weights").hexdigest()

    def _fetch(self, url: str) -> str:
        """Return the canned homelab text or raise its error."""
        if isinstance(self.homelab, Exception):
            raise self.homelab
        return self.homelab.replace(WEIGHTS, f"sha256:{self.digest}")

    def _download(self, url: str, dest: Path, cap: int) -> None:
        """Record the download and write the canned content."""
        self.downloads.append(url)
        dest.write_bytes(self.content)

    def _run(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Record the scanner call and write the canned report."""
        self.runs.append({"cmd": cmd, **kwargs})
        if self.report is not None:
            out = Path(cmd[cmd.index("--output") + 1])
            out.write_text(
                self.report if isinstance(self.report, str) else json.dumps(self.report)
            )
        return subprocess.CompletedProcess(cmd, self.exit_code, "", "")


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    """Return the patched seams."""
    return Env(tmp_path, monkeypatch)


def test_a_clean_scan_passes_and_prints_one_summary(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    """A clean report returns 0 and the summary names pin, digest and counts."""
    assert scan_models.main() == 0
    out = capsys.readouterr().out
    assert "embed" in out and "t:v1" in out and env.digest in out
    assert "files scanned: 1" in out and "bytes scanned: 7" in out


def test_a_blob_with_the_wrong_digest_is_refused_before_scanning(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    """A download whose hash differs fails with both digests and never scans."""
    env.content = b"tampered"
    assert scan_models.main() == 1
    assert env.runs == []
    out = capsys.readouterr()
    assert env.digest in out.out + out.err
    assert hashlib.sha256(b"tampered").hexdigest() in out.out + out.err


def test_a_corrupted_cached_blob_is_replaced_by_a_good_download(env: Env) -> None:
    """A cache file failing its sha256 is unlinked, re-downloaded and scanned."""
    cached = env.blob_dir / f"sha256-{env.digest}"
    cached.write_bytes(b"poisoned")
    assert scan_models.main() == 0
    assert len(env.downloads) == 1 and len(env.runs) == 1
    assert cached.read_bytes() == b"weights"


def test_a_download_that_is_also_wrong_fails_and_leaves_no_blob(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    """A second bad hash fails naming both digests; the file is removed."""
    cached = env.blob_dir / f"sha256-{env.digest}"
    cached.write_bytes(b"poisoned")
    env.content = b"tampered"
    assert scan_models.main() == 1
    assert env.runs == [] and not cached.exists()
    out = capsys.readouterr().out
    assert env.digest in out and hashlib.sha256(b"tampered").hexdigest() in out


def test_a_good_cached_blob_is_rehashed_and_not_downloaded_again(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cache hit skips the download but still computes the sha256."""
    (env.blob_dir / f"sha256-{env.digest}").write_bytes(b"weights")
    calls: list[Path] = []
    real = scan_models.sha256_of

    def spy(path: Path) -> str:
        """Record the hashed path and delegate."""
        calls.append(path)
        return real(path)

    monkeypatch.setattr(scan_models, "sha256_of", spy)
    assert scan_models.main() == 0
    assert env.downloads == [] and len(calls) == 1


class _Resp(io.BytesIO):
    """A urlopen response stand-in."""

    def __init__(self, data: bytes, url: str, length: str | None) -> None:
        """Hold the bytes, final url and optional Content-Length."""
        super().__init__(data)
        self.url = url
        self.headers = {} if length is None else {"Content-Length": length}


def test_a_download_over_the_size_cap_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stream past the cap raises and leaves no partial file behind."""
    monkeypatch.setattr(
        scan_models, "_open", lambda url: _Resp(b"x" * 100, "https://h/x", None)
    )
    dest = tmp_path / "blob"
    with pytest.raises(ValueError, match="cap"):
        scan_models.download_blob("https://h/x", dest, 10)
    assert list(tmp_path.iterdir()) == []


def test_a_content_length_over_the_cap_is_refused_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An honest oversize Content-Length fails without writing anything."""
    monkeypatch.setattr(
        scan_models, "_open", lambda url: _Resp(b"x", "https://h/x", "999")
    )
    with pytest.raises(ValueError, match="cap"):
        scan_models.download_blob("https://h/x", tmp_path / "blob", 10)
    assert list(tmp_path.iterdir()) == []


def test_a_download_within_the_cap_is_renamed_into_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finished stream appears at the destination only after completing."""
    monkeypatch.setattr(
        scan_models, "_open", lambda url: _Resp(b"abc", "https://h/x", "3")
    )
    dest = tmp_path / "blob"
    scan_models.download_blob("https://h/x", dest, 10)
    assert dest.read_bytes() == b"abc" and [p.name for p in tmp_path.iterdir()] == [
        "blob"
    ]


def test_a_final_url_that_is_not_https_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A response served from a non-https URL fails and leaves no file."""
    monkeypatch.setattr(
        scan_models, "_open", lambda url: _Resp(b"abc", "http://h/x", None)
    )
    with pytest.raises(ValueError, match="https"):
        scan_models.download_blob("https://h/x", tmp_path / "blob", 10)
    assert list(tmp_path.iterdir()) == []


def test_a_redirect_to_a_non_https_url_is_refused() -> None:
    """The redirect handler rejects http targets and allows https ones."""
    handler: Any = scan_models._HttpsOnlyRedirect()
    req = urllib.request.Request("https://h/x")
    body = io.BytesIO()
    with pytest.raises(urllib.error.URLError):
        handler.redirect_request(req, body, 302, "Found", {}, "http://evil/x")
    assert handler.redirect_request(req, body, 302, "Found", {}, "https://cdn/x")


def test_the_scan_runs_with_telemetry_disabled_in_its_environment(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scanner env forces both opt-outs over whatever the parent holds."""
    monkeypatch.setenv("PROMPTFOO_DISABLE_TELEMETRY", "0")
    monkeypatch.setenv("NO_ANALYTICS", "0")
    assert scan_models.main() == 0
    run = env.runs[0]
    assert run["env"]["PROMPTFOO_DISABLE_TELEMETRY"] == "1"
    assert run["env"]["NO_ANALYTICS"] == "1"
    assert not run.get("shell") and isinstance(run["cmd"], list)


def test_the_summary_does_not_contain_the_environment(
    env: Env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A secret in the parent environment never reaches the output."""
    monkeypatch.setenv("SECRET_TOKEN", "hunter2-token")
    assert scan_models.main() == 0
    out = capsys.readouterr()
    assert "hunter2-token" not in out.out + out.err


def test_exit_code_2_fails(env: Env) -> None:
    """ModelAudit exit 2 fails even with a clean-looking report."""
    env.exit_code = 2
    assert scan_models.main() == 1


def test_a_missing_report_file_fails(env: Env) -> None:
    """No report written means failure."""
    env.report = None
    assert scan_models.main() == 1


def test_an_unparsable_report_fails(env: Env) -> None:
    """A truncated report fails."""
    env.report = '{"issues": ['
    assert scan_models.main() == 1


def test_exit_code_1_with_a_finding_fails_and_names_the_rule(
    env: Env, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unwaived critical issue returns 1 and prints its rule code."""
    env.exit_code = 1
    env.report = {**CLEAN, "issues": [CRITICAL]}
    assert scan_models.main() == 1
    assert "S201" in capsys.readouterr().out


def test_the_same_finding_passes_when_waived(env: Env) -> None:
    """An unexpired models waiver lets the finding through."""
    env.exit_code = 1
    env.report = {**CLEAN, "issues": [CRITICAL]}
    env.ignores.write_text(
        "python: []\nnpm: []\nmodels:\n  - id: S201\n"
        "    reason: test\n    expires: 2999-01-01\n"
    )
    assert scan_models.main() == 0


def test_an_unwaived_warning_fails(env: Env) -> None:
    """A warning-severity issue blocks."""
    env.exit_code = 1
    env.report = {**CLEAN, "issues": [{**CRITICAL, "severity": "warning"}]}
    assert scan_models.main() == 1


def test_an_expired_waiver_fails_the_run(env: Env) -> None:
    """A bad ignores file returns 1 before anything is fetched."""
    env.ignores.write_text(
        "python: []\nnpm: []\nmodels:\n  - id: S201\n"
        "    reason: test\n    expires: 2000-01-01\n"
    )
    assert scan_models.main() == 1
    assert env.downloads == [] and env.runs == []


def test_a_drift_mismatch_fails_before_the_download(env: Env) -> None:
    """A different homelab digest fails with nothing downloaded or scanned."""
    env.homelab = GOOD_HOMELAB.replace("970a", "970b")
    assert scan_models.main() == 1
    assert env.downloads == [] and env.runs == []


def test_a_homelab_fetch_error_fails(env: Env) -> None:
    """A fetch failure fails closed before the download."""
    env.homelab = urllib.error.URLError("down")
    assert scan_models.main() == 1
    assert env.downloads == [] and env.runs == []


def test_exit_code_1_without_any_finding_is_unusable(env: Env) -> None:
    """Exit 1 with a report showing nothing blocking or waived fails."""
    env.exit_code = 1
    assert scan_models.main() == 1


def test_exit_code_1_with_only_a_waived_finding_passes(env: Env) -> None:
    """Exit 1 explained by a waived finding passes."""
    env.exit_code = 1
    env.report = {**CLEAN, "issues": [CRITICAL]}
    env.ignores.write_text(
        "python: []\nnpm: []\nmodels:\n  - id: S201\n"
        "    reason: test\n    expires: 2999-01-01\n"
    )
    assert scan_models.main() == 0


def test_the_download_gets_the_size_cap_and_the_scan_the_timeout(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cap is 400 MB, the timeout is the constant, the report is off the cache."""
    caps: list[int] = []
    orig = env._download

    def spy(url: str, dest: Path, cap: int) -> None:
        """Record the cap and delegate."""
        caps.append(cap)
        orig(url, dest, cap)

    monkeypatch.setattr(scan_models, "download_blob", spy)
    assert scan_models.main() == 0
    assert caps == [400 * 1024 * 1024]
    run = env.runs[0]
    assert run["timeout"] == scan_models.SCAN_TIMEOUT
    report = Path(run["cmd"][run["cmd"].index("--output") + 1])
    assert env.blob_dir not in report.parents


def test_an_incomplete_read_prints_a_clean_failure(
    env: Env, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An http.client error while fetching or downloading fails cleanly."""
    env.homelab = http.client.IncompleteRead(b"x")
    assert scan_models.main() == 1
    assert capsys.readouterr().out.startswith("FAIL:")

    def boom(url: str, dest: Path, cap: int) -> None:
        """Raise a mid-stream truncation."""
        raise http.client.IncompleteRead(b"x")

    env.homelab = GOOD_HOMELAB
    monkeypatch.setattr(scan_models, "download_blob", boom)
    assert scan_models.main() == 1
    assert capsys.readouterr().out.startswith("FAIL:")


def test_open_refuses_a_non_https_url() -> None:
    """The opener helper rejects http before any connection."""
    with pytest.raises(ValueError, match="https"):
        scan_models._open("http://example.com/x")


def test_open_builds_its_opener_with_the_https_only_redirect_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both the homelab fetch and the blob download go through that opener."""
    handlers: list[tuple[Any, ...]] = []

    class FakeOpener:
        """Serve a canned response."""

        def open(self, url: str, timeout: float) -> _Resp:
            """Return a small https response."""
            return _Resp(b"hi", url, "2")

    def fake_build(*args: Any) -> FakeOpener:
        """Record the handlers."""
        handlers.append(args)
        return FakeOpener()

    monkeypatch.setattr(urllib.request, "build_opener", fake_build)
    assert scan_models.fetch_text("https://h/x") == "hi"
    assert len(handlers) == 1 and scan_models._HttpsOnlyRedirect in handlers[0]


@pytest.mark.parametrize("value", ["absent", 0, None, True, "1", 1.0])
def test_a_scan_that_scanned_nothing_fails_through_main(
    env: Env, value: object
) -> None:
    """Exit 0 with no issues but no files scanned fails."""
    report = dict(CLEAN)
    if value == "absent":
        del report["files_scanned"]
    else:
        report["files_scanned"] = value
    env.report = report
    assert scan_models.main() == 1


def test_exit_code_0_with_a_critical_finding_fails(env: Env) -> None:
    """The report decides, not the exit code: a finding fails on exit 0."""
    env.report = {**CLEAN, "issues": [CRITICAL]}
    assert scan_models.main() == 1


def test_exit_code_0_with_a_waived_finding_passes(env: Env) -> None:
    """A waived finding passes on exit 0."""
    env.report = {**CLEAN, "issues": [CRITICAL]}
    env.ignores.write_text(
        "python: []\nnpm: []\nmodels:\n  - id: S201\n"
        "    reason: test\n    expires: 2999-01-01\n"
    )
    assert scan_models.main() == 0
