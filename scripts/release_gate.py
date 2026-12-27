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
import time
import tomllib
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "grass.release-evidence.v2"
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
    "tests/test_release_gate.py::test_no_evidence_rejects_before_configuration_or_backup",
    "tests/test_release_gate.py::test_invalid_candidate_holds_every_install_mode",
    "tests/test_release_gate.py::test_matching_fixture_evidence_admits_existing_safe_installer",
    "tests/test_release_gate.py::test_first_mcp_connection",
    "tests/test_release_gate.py::test_custom_connection_refused_before_writes",
    "tests/test_release_gate.py::test_report_counts_reject_skip_and_missing_test",
    "tests/test_release_gate.py::test_different_runtime_checkout_is_held",
    "tests/test_release_gate.py::test_incomplete_passing_subset_refused",
    "tests/test_release_gate.py::test_report_integrity",
    "tests/test_release_gate.py::test_qualification_retains_checked_report",
    "tests/test_release_gate.py::test_local_stage_events",
    "tests/test_release_gate.py::test_changed_allowlist_readback_is_refused",
    "tests/test_release_gate.py::test_masked_launcher_is_held",
)
# Pin parameter IDs as well as function names. A partially deselected run may
# otherwise pass even with the right total number of green tests.
PARAMETERS = {
    "test_first_mcp_connection": ("empty", "settings"),
    "test_hard_interruption_retains_blocking_intent_and_never_resends": (
        "crash_before_commit",
        "crash_after_commit",
    ),
    "test_uncertain_write_never_retried": (
        "timeout_applied",
        "timeout_unapplied",
        "server_error",
        "mismatch",
    ),
    "test_expiry_and_revocation_stop_remaining_chunks": ("expiry", "revocation"),
    "test_invalid_candidate_holds_every_install_mode": tuple(
        f"{defect}-operation{i}"
        for defect in (
            "changed_commit",
            "skip",
            "wrong_test_set",
            "stale_review",
            "dirty",
        )
        for i in range(4)
    ),
    "test_different_runtime_checkout_is_held": tuple(
        f"operation{i}-other" for i in range(4)
    ),
}
REQUIRED_CASES = sorted(
    selector + (f"[{variant}]" if variant else "")
    for selector in REQUIRED_TESTS
    for variant in PARAMETERS.get(selector.split("::")[1], ("",))
)
MAX_RECORD_BYTES = 256 * 1024


@contextmanager
def local_stage(mode: str) -> Iterator[dict]:
    """One offline CLI invocation, one stage. Emit only aggregate events."""
    run = uuid.uuid4().hex
    clock = time.monotonic_ns()
    started = datetime.now(UTC).isoformat()
    state = {"readback_state": "NOT_ATTEMPTED", "coverage": {}, "checkpoint": None}

    def emit(status: str, reason: str, action: str) -> None:
        now = datetime.now(UTC).isoformat()
        elapsed = (time.monotonic_ns() - clock) // 1_000_000
        running = status == "RUNNING"
        event = {
            "schema": "canvas.local-release-event.v1",
            "event_id": f"{run}:{status}",
            "run_id": run,
            "sequence_id": run,
            "stage": "gradebook_release",
            "attempt": 1,
            "mode": mode,
            "effective_mode": mode,
            "phase": "START" if running else "TERMINAL",
            "stage_status": status,
            "reason": reason,
            "next_action": action,
            "receipt_state": "OBSERVED",
            "utc_at": now,
            "run_started_at": started,
            "execution_started_at": started,
            "stage_started_at": started,
            "stage_finished_at": None if running else now,
            "elapsed_ms": elapsed,
            "execution_elapsed_ms": elapsed,
            "run_elapsed_ms": elapsed,
            "waiting_ms": None,
            "usage": {
                "scope": "offline_release_only",
                "new_provider_calls": 0,
                "new_input_tokens": 0,
                "new_output_tokens": 0,
                "new_estimated_cost_usd": 0,
                "billed_cost_usd": None,
            },
            **state,
        }
        print(json.dumps(event), file=sys.stderr, flush=True)

    emit("RUNNING", "STARTED", "WAIT")
    try:
        yield state
    except BaseException as error:
        if state["readback_state"] == "PENDING" or isinstance(error, KeyboardInterrupt):
            state["readback_state"] = "UNKNOWN"
            emit("UNKNOWN", "INTERRUPTED_OR_UNVERIFIED", "RECONCILE")
        elif isinstance(error, (ValueError, OSError, subprocess.CalledProcessError)):
            emit("HELD", "CHECK_FAILED", "REVIEW")
        else:
            emit("ERROR", "UNEXPECTED_ERROR", "REVIEW")
        raise
    else:
        if state["readback_state"] == "UNCHANGED":
            emit("SKIPPED", "ALREADY_CURRENT", "NONE")
        elif state["readback_state"] == "VERIFIED":
            emit("COMPLETE", "VERIFIED", "NONE")
        else:
            emit("UNKNOWN", "MISSING_READBACK", "RECONCILE")
            raise ValueError("Missing release stage readback.")


def check_target(root: Path) -> None:
    """The fixed deployment template must launch this exact clean checkout."""
    template = (root / "config/sdm-gradebook.toml.example").read_text(encoding="utf-8")
    target = tomllib.loads(template)["mcp_servers"]["canvas-gradebook"]
    launcher = root / "scripts/sdm_gradebook_launcher.py"
    command = root / ".venv/bin/python"
    if (
        target.get("cwd") != str(root)
        or target.get("args") != [str(launcher)]
        or target.get("command") != str(command)
        or launcher.resolve() != launcher
        or not launcher.is_file()
        or command.parent.resolve() != command.parent
        or not command.is_file()
        or not os.access(command, os.X_OK)
    ):
        raise ValueError("The configured launcher must use the qualified checkout.")


def clean_revision(root: Path) -> str:
    """Measure the exact committed tree at a clean checkout, not a tracking tip."""

    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "-C", str(root), *args],
            text=True,
            stderr=subprocess.PIPE,
            env={
                key: val
                for key, val in os.environ.items()
                if not key.startswith("GIT_")
            },
        ).strip()

    if Path(git("rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise ValueError("Release gate requires the repository root.")
    revision = git("rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or git(
        "status", "--porcelain", "--untracked-files=all"
    ):
        raise ValueError("Release gate requires a clean exact revision.")
    # Git status alone can omit changes to paths with local index overrides.
    if any(
        line.startswith("S ") or line[:1].islower()
        for line in git("ls-files", "-v").splitlines()
    ):
        raise ValueError("Release gate cannot verify masked checkout paths.")
    return revision


def read_json(path: Path) -> dict:
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > MAX_RECORD_BYTES
    ):
        raise ValueError("Release evidence requires a bounded regular file.")
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except RecursionError as error:
        raise ValueError("Excessive nesting in release evidence.") from error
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
        or "installed_revision" not in evidence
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
        counts["passed"] != len(REQUIRED_CASES)
        or any(counts[key] for key in ("failed", "errors", "skipped"))
    ):
        raise ValueError("Every mandatory regression must pass without skips.")
    report = evidence.get("test_report_xml")
    if not isinstance(report, str) or hashlib.sha256(
        report.encode()
    ).hexdigest() != evidence.get("test_report_sha256"):
        raise ValueError("Exact local test report digest is required.")
    if summarize_report(report) != counts:
        raise ValueError("Test result disagrees with the retained report.")
    validate_review(evidence.get("independent_review"), revision)


def require_release_evidence(path: Path, root: Path = ROOT) -> dict:
    if path.resolve().is_relative_to(root.resolve()) or (
        os.name == "posix"
        and (path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid())
    ):
        raise ValueError("Use owner-only release evidence outside this checkout.")
    evidence = read_json(path)
    validate_evidence(evidence, clean_revision(root))
    check_target(root)
    return evidence


def parse_report(report: str) -> ET.Element:
    # Pytest needs neither DTDs nor custom entities. Refuse both before parsing.
    if len(report) > MAX_RECORD_BYTES or "<!" in report or "\x00" in report:
        raise ValueError("Unexpected test report content.")
    try:
        return ET.fromstring(report)
    except ET.ParseError as error:
        raise ValueError("Malformed test report.") from error


def summarize_report(report: str) -> dict[str, int]:
    """Verify the complete pytest case inventory, including all parameter IDs."""
    suite = parse_report(report)
    if (
        suite.tag != "testsuite"
        or suite.get("tests") != str(len(REQUIRED_CASES))
        or any(suite.get(field) != "0" for field in ("failures", "errors", "skipped"))
        or any(case.tag != "testcase" or len(case) for case in suite)
    ):
        raise ValueError("Every mandatory regression must pass without skips.")
    cases = sorted(
        case.get("classname", "").replace(".", "/") + ".py::" + case.get("name", "")
        for case in suite
    )
    if cases != REQUIRED_CASES:
        raise ValueError("Expected exactly one pass for every mandatory case.")
    return {"passed": len(cases), "failed": 0, "errors": 0, "skipped": 0}


def private_report(path: Path) -> str:
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size > MAX_RECORD_BYTES
    ):
        raise ValueError("Expected a bounded pytest report.")
    suites = parse_report(path.read_text(encoding="utf-8"))
    if suites.tag != "testsuites" or len(suites) != 1:
        raise ValueError("Expected one pytest suite.")
    suite = suites[0]
    suite.attrib.pop("hostname", None)
    return ET.tostring(suite, encoding="unicode")


def qualify(
    review_path: Path,
    output_path: Path,
    root: Path = ROOT,
    *,
    event: dict | None = None,
) -> dict:
    if review_path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Keep the private review outside this checkout.")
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
        xml = private_report(report)
        counts = summarize_report(xml)
        if clean_revision(root) != revision:
            raise ValueError("Candidate revision changed during qualification.")
        evidence = {
            "schema": SCHEMA,
            "repository": "canvas-mcp",
            "source_revision": revision,
            "tested_revision": revision,
            "test_cases": list(REQUIRED_TESTS),
            "test_result": counts,
            "test_report_xml": xml,
            "test_report_sha256": hashlib.sha256(xml.encode()).hexdigest(),
            "independent_review": review,
            "installed_revision": None,
            "native_acceptance": "NOT_YET_VERIFIED",
        }
        validate_evidence(evidence, revision)
        with open(
            output_path,
            "x",
            encoding="utf-8",
            opener=lambda path, flags: os.open(path, flags, 0o600),
        ) as file:
            if event is not None:
                event.update(
                    checkpoint=revision, coverage=counts, readback_state="PENDING"
                )
            json.dump(evidence, file, indent=2)
            file.write("\n")
        if read_json(output_path) != evidence:
            raise ValueError("Qualification evidence readback failed.")
        if event is not None:
            event["readback_state"] = "VERIFIED"
        return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        with local_stage("QUALIFY") as event:
            qualify(args.review, args.output, event=event)
    except (ValueError, OSError, ET.ParseError, subprocess.CalledProcessError):
        parser.error(
            "Qualification failed. Inspect the private review, test output and evidence before retry."
        )


if __name__ == "__main__":
    main()
