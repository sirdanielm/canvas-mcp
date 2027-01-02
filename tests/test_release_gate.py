"""Release adoption regressions; all data and installer destinations are fictional."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "release_gate", ROOT / "scripts/release_gate.py"
)
assert spec is not None and spec.loader is not None
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


@pytest.fixture
def checkout(tmp_path, request):
    root = tmp_path / "repo"
    for relative in (
        "scripts/release_gate.py",
        "scripts/install_gradebook_connection.py",
        "config/sdm-gradebook.toml.example",
        ".gitignore",
    ):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)

    # Each template is part of its own committed fixture. Never use a real target.
    template = root / "config/sdm-gradebook.toml.example"
    data = template.read_text(encoding="utf-8")
    default_root = tomllib.loads(data)["mcp_servers"]["canvas-gradebook"]["cwd"]
    target_root = getattr(request, "param", "repo")
    for suffix in ("", "/.venv/bin/python", "/scripts/sdm_gradebook_launcher.py"):
        data = data.replace(
            json.dumps(default_root + suffix),
            json.dumps(str(tmp_path / target_root / suffix.lstrip("/"))),
        )
    template.write_text(data, encoding="utf-8")
    (root / "scripts/sdm_gradebook_launcher.py").touch()
    (root / ".venv/bin").mkdir(parents=True)
    (root / ".venv/bin/python").touch()
    (root / ".venv/bin/python").chmod(0o700)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True)

    git("init", "-q")
    git("add", ".")
    git(
        "-c",
        "user.name=Fictional",
        "-c",
        "user.email=fictional@example.test",
        "commit",
        "-qm",
        "fixture",
    )
    return root, git("rev-parse", "HEAD").strip()


def example_evidence(revision):
    suite = ET.Element(
        "testsuite",
        tests=str(len(gate.REQUIRED_CASES)),
        failures="0",
        errors="0",
        skipped="0",
    )
    for case in gate.REQUIRED_CASES:
        filename, name = case.split("::")
        ET.SubElement(
            suite,
            "testcase",
            classname=filename.removesuffix(".py").replace("/", "."),
            name=name,
        )
    xml = ET.tostring(suite, encoding="unicode")
    return {
        "schema": gate.SCHEMA,
        "repository": "canvas-mcp",
        "source_revision": revision,
        "tested_revision": revision,
        "test_cases": list(gate.REQUIRED_TESTS),
        "test_result": {
            "passed": len(gate.REQUIRED_CASES),
            "failed": 0,
            "errors": 0,
            "skipped": 0,
        },
        "test_report_xml": xml,
        "test_report_sha256": hashlib.sha256(xml.encode()).hexdigest(),
        "independent_review": {
            "kind": "independent_codex",
            "source_revision": revision,
            "reference": "fictional fixture; not actual review",
            "disposition": "PASS",
        },
        "installed_revision": None,
        "native_acceptance": "NOT_YET_VERIFIED",
    }


@pytest.fixture
def invocation(tmp_path, checkout):
    root, revision = checkout
    config = tmp_path / "config.toml"
    config.write_text('[mcp_servers.other]\ncommand = "unchanged"\n', encoding="utf-8")
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps(example_evidence(revision)), encoding="utf-8")
    evidence_path.chmod(0o600)
    base = [
        sys.executable,
        str(root / "scripts/install_gradebook_connection.py"),
        "--config",
        str(config),
    ]
    return config, evidence_path, base, root


def test_no_evidence_rejects_before_configuration_or_backup(invocation):
    config, _, base, _ = invocation
    before = config.read_bytes()
    result = subprocess.run(base, capture_output=True, text=True)
    assert result.returncode != 0 and "--release-evidence" in result.stderr
    assert config.read_bytes() == before
    assert not list(config.parent.glob("config.before-*.toml"))


@pytest.mark.parametrize(
    "operation", [[], ["--upgrade"], ["--add-get-controls"], ["--add-batch-controls"]]
)
@pytest.mark.parametrize(
    "defect", ["changed_commit", "skip", "wrong_test_set", "stale_review", "dirty"]
)
def test_invalid_candidate_holds_every_install_mode(invocation, operation, defect):
    config, path, base, root = invocation
    evidence = json.loads(path.read_text(encoding="utf-8"))
    if defect == "changed_commit":
        evidence["tested_revision"] = "a" * 40
    elif defect == "skip":
        evidence["test_result"]["skipped"] = 1
    elif defect == "wrong_test_set":
        evidence["test_cases"] = evidence["test_cases"][:-1]
    elif defect == "stale_review":
        evidence["independent_review"]["source_revision"] = "b" * 40
    else:
        (root / "unexpected_source.py").write_text(
            "# untracked checkout change", encoding="utf-8"
        )
    path.write_text(json.dumps(evidence), encoding="utf-8")
    before = config.read_bytes()
    result = subprocess.run(
        [*base, "--release-evidence", str(path), *operation],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "Release qualification refused" in result.stderr
    assert config.read_bytes() == before
    assert not list(config.parent.glob("config.before-*.toml"))


def test_matching_fixture_evidence_admits_existing_safe_installer(invocation):
    config, path, base, _ = invocation
    result = subprocess.run(
        [*base, "--release-evidence", str(path)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    entries = tomllib.loads(config.read_text(encoding="utf-8"))["mcp_servers"]
    assert entries["other"] == {"command": "unchanged"}
    assert "--enable-push" not in entries["canvas-gradebook"]["args"]
    assert "--enable-comments" not in entries["canvas-gradebook"]["args"]
    assert "confirm_gradebook_push" not in entries["canvas-gradebook"]["enabled_tools"]
    assert json.loads(result.stderr.splitlines()[-1])["stage_status"] == "COMPLETE"
    before = config.read_bytes()
    replay = subprocess.run(
        [*base, "--release-evidence", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(replay.stderr.splitlines()[-1])["stage_status"] == "SKIPPED"
    assert config.read_bytes() == before
    assert len(list(config.parent.glob("config.before-*.toml"))) == 1


@pytest.mark.parametrize(
    "original",
    [b"", b"# Keep these settings\r\n[features]\r\nexample = true\r\n"],
    ids=["empty", "settings"],
)
def test_first_mcp_connection(invocation, original):
    config, path, base, root = invocation
    config.write_bytes(original)
    cmd = [*base, "--release-evidence", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stderr.splitlines()[-1])["stage_status"] == "COMPLETE"
    installed = config.read_bytes()
    assert installed.startswith(original)
    expected = tomllib.loads(original.decode())
    template = root / "config/sdm-gradebook.toml.example"
    expected.update(tomllib.loads(template.read_text(encoding="utf-8")))
    assert tomllib.loads(installed.decode()) == expected
    replay = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert json.loads(replay.stderr.splitlines()[-1])["stage_status"] == "SKIPPED"
    assert config.read_bytes() == installed
    backups = list(config.parent.glob("config.before-*.toml"))
    assert len(backups) == 1 and backups[0].read_bytes() == original


def test_custom_connection_refused_before_writes(invocation):
    config, path, base, root = invocation
    template = root / "config/sdm-gradebook.toml.example"
    original = (
        template.read_text(encoding="utf-8")
        .replace("sdm_gradebook_launcher.py", "custom_read_only.py")
        .encode()
    )
    config.write_bytes(original)
    for args in ([], ["--upgrade"], ["--add-get-controls"], ["--add-batch-controls"]):
        result = subprocess.run(
            [*base, "--release-evidence", str(path), *args],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 2
        terminal = json.loads(result.stderr.splitlines()[1])
        assert terminal["stage_status"] == "HELD"
        assert terminal["readback_state"] == "NOT_ATTEMPTED"
        assert config.read_bytes() == original
        assert not list(config.parent.glob("config.before-*.toml"))


def test_report_counts_reject_skip_and_missing_test():
    evidence = example_evidence("a" * 40)
    gate.validate_evidence(evidence, "a" * 40)
    evidence["test_result"]["passed"] = 0
    with pytest.raises(ValueError, match="Every mandatory regression"):
        gate.validate_evidence(evidence, "a" * 40)


@pytest.mark.parametrize("checkout", ["other"], indirect=True)
@pytest.mark.parametrize(
    "operation", [[], ["--upgrade"], ["--add-get-controls"], ["--add-batch-controls"]]
)
def test_different_runtime_checkout_is_held(invocation, operation):
    config, path, base, _ = invocation
    before = config.read_bytes()
    result = subprocess.run(
        [*base, "--release-evidence", str(path), *operation],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0 and "Release qualification refused" in result.stderr
    assert json.loads(result.stderr.splitlines()[1])["stage_status"] == "HELD"
    assert config.read_bytes() == before
    assert not list(config.parent.glob("config.before-*.toml"))


def test_incomplete_passing_subset_refused():
    evidence = example_evidence("a" * 40)
    evidence["test_result"]["passed"] = 18
    with pytest.raises(ValueError):
        gate.validate_evidence(evidence, "a" * 40)


def test_report_integrity():
    revision = "a" * 40
    for invalid in (
        "<bad",
        "<!DOCTYPE testsuite><testsuite />",
        "X" * (gate.MAX_RECORD_BYTES + 1),
    ):
        with pytest.raises(ValueError):
            gate.parse_report(invalid)
    for defect in ("digest", "duplicate", "unrelated", "skip", "error", "missing"):
        evidence = example_evidence(revision)
        tree = ET.fromstring(evidence["test_report_xml"])
        if defect == "duplicate":
            tree[0].attrib = tree[1].attrib
        elif defect == "unrelated":
            tree[0].set("name", "test_unrelated")
        elif defect == "missing":
            tree.remove(tree[0])
        elif defect in ("skip", "error"):
            ET.SubElement(tree[0], "skipped" if defect == "skip" else "error")
        evidence["test_report_xml"] = xml = ET.tostring(tree, encoding="unicode")
        evidence["test_report_sha256"] = (
            "f" * 64 if defect == "digest" else hashlib.sha256(xml.encode()).hexdigest()
        )
        with pytest.raises(ValueError):
            gate.validate_evidence(evidence, revision)


def test_qualification_retains_checked_report(tmp_path, checkout, monkeypatch, capsys):
    root, revision = checkout
    review = tmp_path / "review.json"
    evidence = example_evidence(revision)
    review.write_text(json.dumps(evidence["independent_review"]), encoding="utf-8")
    output = tmp_path / "result.json"
    original = subprocess.run
    suite = ET.fromstring(evidence["test_report_xml"])
    suite.set("hostname", "fictional-host")

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        if "--junitxml" not in command:
            return original(command, **kwargs)
        assert kwargs["cwd"] == root
        assert "PYTEST_ADDOPTS" not in kwargs["env"]
        assert command[-len(gate.REQUIRED_TESTS) :] == list(gate.REQUIRED_TESTS)
        report = Path(command[command.index("--junitxml") + 1])
        report.write_text(
            "<testsuites>" + ET.tostring(suite, encoding="unicode") + "</testsuites>",
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    qualified = gate.qualify(review, output, root)
    assert "fictional-host" not in qualified["test_report_xml"]
    if os.name == "posix":
        assert output.stat().st_mode & 0o777 == 0o600
    assert gate.require_release_evidence(output, root) == qualified
    before = output.read_bytes()
    with pytest.raises(ValueError):
        gate.qualify(review, output, root)
    assert output.read_bytes() == before
    # Losing readback after an exclusive write leaves a real receipt. Preserve
    # it for reconciliation even though this run cannot claim verification.
    uncertain = tmp_path / "uncertain.json"
    read = gate.read_json

    def mismatched_read(path: Path) -> dict:
        return {} if path == uncertain else read(path)

    with monkeypatch.context() as patch:
        patch.setattr(gate, "read_json", mismatched_read)
        with pytest.raises(ValueError, match="readback failed"):
            with gate.local_stage("QUALIFY") as state:
                gate.qualify(review, uncertain, root, event=state)
    terminal = json.loads(capsys.readouterr().err.splitlines()[-1])
    assert terminal["stage_status"] == terminal["readback_state"] == "UNKNOWN"
    assert terminal["next_action"] == "RECONCILE"
    assert terminal["checkpoint"] == revision
    assert read(uncertain) == qualified

    suite.remove(suite[0])
    with pytest.raises(ValueError):
        gate.qualify(review, tmp_path / "filtered.json", root)
    assert not (tmp_path / "filtered.json").exists()
    if os.name == "posix":
        output.chmod(0o644)
        with pytest.raises(ValueError):
            gate.require_release_evidence(output, root)


def test_local_stage_events(capsys):
    def run_qualification(error: BaseException | None) -> None:
        with gate.local_stage("QUALIFY") as state:
            if error is not None:
                raise error
            state.update(readback_state="VERIFIED", coverage={"passed": 1})

    with pytest.raises(ValueError, match="Missing release stage readback"):
        with gate.local_stage("INSTALL"):
            pass
    assert '"stage_status": "UNKNOWN"' in capsys.readouterr().err
    runs = set()
    for status, error in (
        ("HELD", ValueError("fake-secret")),
        ("UNKNOWN", KeyboardInterrupt("fake-secret")),
        ("ERROR", RuntimeError("fake-secret")),
        ("COMPLETE", None),
    ):
        if error is None:
            run_qualification(None)
        else:
            with pytest.raises(type(error)) as caught:
                run_qualification(error)
            assert caught.value is error
        raw = capsys.readouterr().err
        assert "fake-secret" not in raw
        start, end = map(json.loads, raw.splitlines())
        assert start["stage_status"] == "RUNNING" and end["stage_status"] == status
        assert start["stage_finished_at"] is None
        assert start["event_id"] != end["event_id"]
        assert start["run_id"] == end["run_id"] == end["sequence_id"]
        assert start["run_id"] not in runs
        runs.add(start["run_id"])
        assert datetime.fromisoformat(
            end["stage_finished_at"]
        ) >= datetime.fromisoformat(start["stage_started_at"])
        assert (
            end["run_elapsed_ms"]
            == end["execution_elapsed_ms"]
            == end["elapsed_ms"]
            >= 0
        )
        assert end["usage"]["new_provider_calls"] == 0
        assert end["usage"]["billed_cost_usd"] is None
        if status == "UNKNOWN":
            assert (
                end["readback_state"] == "UNKNOWN" and end["next_action"] == "RECONCILE"
            )
        if status == "COMPLETE":
            assert end["coverage"] == {"passed": 1}


def test_changed_allowlist_readback_is_refused(invocation, monkeypatch, capsys):
    config, _, _, root = invocation
    spec = importlib.util.spec_from_file_location(
        "installer", root / "scripts/install_gradebook_connection.py"
    )
    assert spec is not None and spec.loader is not None
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    template = (root / "config/sdm-gradebook.toml.example").read_text(encoding="utf-8")
    original = (
        template.split("enabled_tools = ")[0]
        + 'enabled_tools = ["get_canvas_gradebook"]\n'
    )
    config.write_text(original, encoding="utf-8")

    def stale_readback(source, destination):
        assert destination == config
        assert Path(source).is_file()
        # Leave the previous allowlist visible, simulating a lost update.

    monkeypatch.setattr(installer.os, "replace", stale_readback)
    with pytest.raises(ValueError, match="allowlist readback"):
        with gate.local_stage("ADD_GET") as event:
            installer.add_get_controls(config, event=event)
    terminal = json.loads(capsys.readouterr().err.splitlines()[-1])
    assert terminal["stage_status"] == terminal["readback_state"] == "UNKNOWN"
    assert terminal["next_action"] == "RECONCILE"


def test_masked_launcher_is_held(checkout):
    root, _ = checkout
    launcher = "scripts/sdm_gradebook_launcher.py"
    subprocess.run(
        ["git", "-C", str(root), "update-index", "--assume-unchanged", launcher],
        check=True,
    )
    (root / launcher).write_text("# Unreviewed change", encoding="utf-8")
    with pytest.raises(ValueError):
        gate.clean_revision(root)
