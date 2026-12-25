"""Release adoption regressions; all data and installer destinations are fictional."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "release_gate", ROOT / "scripts/release_gate.py"
)
assert spec is not None and spec.loader is not None
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


@pytest.fixture
def checkout(tmp_path):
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
    return {
        "schema": gate.SCHEMA,
        "repository": "canvas-mcp",
        "source_revision": revision,
        "tested_revision": revision,
        "test_cases": list(gate.REQUIRED_TESTS),
        "test_result": {"passed": 35, "failed": 0, "errors": 0, "skipped": 0},
        "test_report_sha256": "c" * 64,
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
    "operation", [[], ["--add-get-controls"], ["--add-batch-controls"]]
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


def test_report_counts_reject_skip_and_missing_test():
    evidence = example_evidence("a" * 40)
    gate.validate_evidence(evidence, "a" * 40)
    evidence["test_result"]["passed"] = 0
    with pytest.raises(ValueError, match="Every mandatory regression"):
        gate.validate_evidence(evidence, "a" * 40)
