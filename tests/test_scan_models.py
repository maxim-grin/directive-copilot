import hashlib
from pathlib import Path

import pytest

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
        {"issues": None, "has_errors": False, "incomplete_coverage": False},
        {"issues": {}, "has_errors": False, "incomplete_coverage": False},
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
