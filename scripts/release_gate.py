"""Local evidence gate for the SDM gradebook connection installer.

This is a candidate-specific, operator-controlled release qualification record,
not a credential, classroom approval, or claim that a release has been loaded.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "grass.release-evidence.v1"
# Deliberately select the mature offline behavior checks. Keep the list explicit:
# an unrelated green suite, a filtered-out test, or a skip is not evidence.
REQUIRED_TESTS = (
    "tests/test_gradebook_get_refresh_request.py::test_busy_then_free_waits_before_every_google_call_and_sends_once",
    "tests/test_gradebook_get_refresh_request.py::test_real_other_process_lock_handoff_stays_pre_admission",
    "tests/test_gradebook_get_refresh_request.py::test_lock_wait_does_not_weaken_fresh_heartbeat_gate",
    "tests/test_gradebook_get_refresh_request.py::test_hard_interruption_retains_blocking_intent_and_never_resends",
    "tests/test_gradebook_get_refresh_request.py::test_lost_post_response_is_read_back_once_and_never_reposted",
    "tests/test_gradebook_get_only_worker.py::test_get_only_lost_response_after_commit_verifies_without_resending",
    "tests/test_gradebook_google.py::test_preflighted_timeout_never_refreshes_or_retries",
    "tests/test_gradebook_google.py::test_quota_cooldown_cannot_extend_whole_capture_deadline",
    "tests/test_gradebook_publish.py::test_expired_confirmation_never_writes",
    "tests/test_gradebook_publish.py::test_uncertain_write_never_retried",
    "tests/test_gradebook_publish.py::test_crash_checkpoint_readback_does_not_send",
    "tests/test_gradebook_batch_publish.py::test_one_approval_survives_between_chunks_without_extending_legacy_tokens",
    "tests/test_gradebook_batch_publish.py::test_expiry_and_revocation_stop_remaining_chunks",
    "tests/test_gradebook_batch_publish.py::test_class_sized_review_is_not_a_chunk_limit",
    "tests/test_gradebook_google_authorize.py::test_authorize_pkce_state_narrow_scope_and_private_exclusive_save",
    "tests/test_gradebook_google_authorize.py::test_callback_handler_state_timeout_disconnect_and_quiet_errors",
    "tests/test_gradebook_get_controls_install.py::test_known_previous_timeout_upgrades_without_changing_action_gates",
    "tests/test_release_gate.py",
)
MAX_RECORD_BYTES = 256 * 1024


def clean_revision(root: Path) -> str:
    """Measure the exact committed tree at a clean checkout, not a tracking tip."""

    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "-C", str(root), *args], text=True
        ).strip()

    if Path(git("rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise ValueError("Release gate requires the repository root.")
    revision = git("rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or git(
        "status", "--porcelain", "--untracked-files=all"
    ):
        raise ValueError("Release gate requires a clean exact revision.")
    return revision


def read_json(path: Path) -> dict:
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > MAX_RECORD_BYTES
    ):
        raise ValueError("Release evidence requires a bounded regular file.")
    metadata = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError("Invalid release evidence object.")
    return metadata


def validate_review(review: object, revision: str) -> None:
    # A human release owner's independent review reference is an attestation.
    # This local check does not authenticate a Codex reviewer or grant approval.
    if (
        not isinstance(review, dict)
        or set(review) != {"kind", "source_revision", "reference", "disposition"}
        or review["kind"] != "independent_codex"
        or review["source_revision"] != revision
        or review["disposition"] != "PASS"
    ):
        raise ValueError("Independent review of the exact revision is required.")
    reference = review["reference"]
    if not isinstance(reference, str) or not reference.strip() or len(reference) > 500:
        raise ValueError("A review record reference is required.")


def validate_evidence(evidence: dict, revision: str) -> None:
    if (
        evidence.get("schema") != SCHEMA
        or evidence.get("repository") != "canvas-mcp"
        or evidence.get("source_revision") != revision
        or evidence.get("tested_revision") != revision
        or evidence.get("test_cases") != list(REQUIRED_TESTS)
        or evidence.get("installed_revision") is not None
        or evidence.get("native_acceptance") != "NOT_YET_VERIFIED"
    ):
        raise ValueError("Release evidence does not match this candidate and policy.")
    counts = evidence.get("test_result")
    if not isinstance(counts, dict) or set(counts) != {
        "passed",
        "failed",
        "errors",
        "skipped",
    }:
        raise ValueError("Mandatory test result is missing.")
    if any(type(value) is not int or value < 0 for value in counts.values()) or (
        counts["passed"] < len(REQUIRED_TESTS)
        or any(counts[key] for key in ("failed", "errors", "skipped"))
    ):
        raise ValueError("Every mandatory regression must pass without skips.")
    if not isinstance(evidence.get("test_report_sha256"), str) or not re.fullmatch(
        r"[0-9a-f]{64}", evidence["test_report_sha256"]
    ):
        raise ValueError("Exact local test report digest is required.")
    validate_review(evidence.get("independent_review"), revision)


def require_release_evidence(path: Path, root: Path = ROOT) -> dict:
    evidence = read_json(path)
    validate_evidence(evidence, clean_revision(root))
    return evidence


def summarize_report(report: Path) -> dict[str, int]:
    root = ET.parse(report).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for suite in suites:
        tests = int(suite.attrib["tests"])
        failed = int(suite.attrib["failures"])
        errors = int(suite.attrib["errors"])
        skipped = int(suite.attrib["skipped"])
        counts["passed"] += tests - failed - errors - skipped
        counts["failed"] += failed
        counts["errors"] += errors
        counts["skipped"] += skipped
    return counts


def qualify(review_path: Path, output_path: Path, root: Path = ROOT) -> dict:
    revision = clean_revision(root)
    review = read_json(review_path)
    validate_review(review, revision)
    if output_path.resolve().is_relative_to(root.resolve()) or output_path.exists():
        raise ValueError(
            "Use a new private output file outside the candidate checkout."
        )
    if (root / ".env").exists():
        raise ValueError("Qualify in an isolated checkout without a live .env.")
    with tempfile.TemporaryDirectory(prefix="canvas-mcp-qualification-") as directory:
        sandbox = Path(directory)
        report = sandbox / "pytest.xml"
        # No inherited school credentials, PYTEST_ADDOPTS, or alternate source paths.
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(sandbox),
            "TMPDIR": str(sandbox),
            "PYTHONPATH": str(root / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "CANVAS_API_URL": "https://school.example",
            "CANVAS_API_TOKEN": "fictional-test-token",
        }
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "--junitxml",
                str(report),
                *REQUIRED_TESTS,
            ],
            cwd=root,
            env=env,
            check=True,
        )
        counts = summarize_report(report)
        if clean_revision(root) != revision:
            raise ValueError("Candidate revision changed during qualification.")
        evidence = {
            "schema": SCHEMA,
            "repository": "canvas-mcp",
            "source_revision": revision,
            "tested_revision": revision,
            "test_cases": list(REQUIRED_TESTS),
            "test_result": counts,
            "test_report_sha256": hashlib.sha256(report.read_bytes()).hexdigest(),
            "independent_review": review,
            "installed_revision": None,
            "native_acceptance": "NOT_YET_VERIFIED",
        }
        validate_evidence(evidence, revision)
        with open(
            output_path, "x", opener=lambda path, flags: os.open(path, flags, 0o600)
        ) as file:
            json.dump(evidence, file, indent=2)
            file.write("\n")
        return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    qualify(args.review, args.output)


if __name__ == "__main__":
    main()
