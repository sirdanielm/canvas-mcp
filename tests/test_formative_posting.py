"""Fictional staging and saved GET packets exercised through the operator command."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

Row = dict[str, Any]
ORIGIN = "https://classroom.example.invalid"
COURSE = "730001"
ASSIGNMENT = "840002"
SUBMITTED = "2025-02-01T09:00:00Z"
STAGED = "2025-02-02T09:00:00Z"
AFTER = "2025-02-02T09:30:00Z"
FINISHED = "2025-02-02T10:00:00Z"


def put(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def target(user: int = 950003, submission: int = 960004) -> Row:
    return {
        "course": "lab",
        "course_id": COURSE,
        "assignment_id": ASSIGNMENT,
        "user_id": user,
        "submission_id": submission,
        "attempt": 1,
        "submitted_at": SUBMITTED,
        "score": 18,
        "points_possible": "18.0",
        "current_canvas_score": None,
        "status": "STAGED",
        "evidence_digest": "a" * 64,
        "key": hashlib.sha256(f"{COURSE}:{ASSIGNMENT}:{user}".encode()).hexdigest()[
            :16
        ],
    }


def stage(root: Path, targets: list[Row]) -> None:
    directory = root / "stage"
    put(directory / "staged-targets.private.json", targets)
    put(directory / "plan.private.json", {"targets": [*targets, {"status": "HELD"}]})
    put(
        directory / "verified.safe.json",
        {
            "workbook_verified": True,
            "all_existing_teacher_fields_preserved": True,
            "at": STAGED,
            "staged": len(targets),
            "held": 1,
        },
    )


def assignment() -> Row:
    return {
        "id": int(ASSIGNMENT),
        "course_id": int(COURSE),
        "points_possible": 18,
        "html_url": f"{ORIGIN}/courses/{COURSE}/assignments/{ASSIGNMENT}",
    }


def enrollment(t: Row) -> Row:
    return {
        "user_id": t["user_id"],
        "course_id": COURSE,
        "type": "StudentEnrollment",
        "enrollment_state": "active",
    }


def submission(t: Row) -> Row:
    return {
        "id": t["submission_id"],
        "assignment_id": int(ASSIGNMENT),
        "user_id": t["user_id"],
        "attempt": 1,
        "submitted_at": SUBMITTED,
        "score": "18",
        "entered_score": 18.0,
        "workflow_state": "graded",
        "grade_matches_current_submission": True,
        "posted_at": AFTER,
        "excused": None,
        "assignment_visible": True,
        "private_note": "fictional-private-marker",
    }


def snapshot(root: Path, targets: list[Row], *, archive: bool = False) -> None:
    directory = root / "snapshot"
    roster = [enrollment(t) for t in targets]
    subs = [submission(t) for t in targets]
    if archive:
        put(
            directory / "ARCHIVE-READBACK.safe.json",
            {
                "capture_id": directory.name,
                "status": "VERIFIED",
                "assignment_endpoint_scope_complete": True,
            },
        )
        put(
            directory / "manifest.safe.json",
            {
                "capture_id": directory.name,
                "started_at": STAGED,
                "finished_at": FINISHED,
            },
        )
        put(
            directory / "lab/gradebook-verified.private.json",
            {"origin": ORIGIN, "course_id": COURSE},
        )
        put(directory / "lab/assignments.json", [assignment()])
        put(directory / "lab/active-enrollments-verified.private.json", roster)
        put(directory / f"lab/submissions/{ASSIGNMENT}.private.json", subs)
    else:
        put(
            directory / "get-receipt.safe.json",
            {
                "courses": 1,
                "scope_courses": ["lab"],
                "started_at": STAGED,
                "at": FINISHED,
            },
        )
        put(directory / "lab-assignments.private.json", [assignment()])
        put(directory / "lab-roster.private.json", roster)
        put(directory / f"lab-{ASSIGNMENT}.private.json", subs)


def run(root: Path, *args: str) -> tuple[int, Row]:
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "canvas_mcp.gradebook.formative_posting",
            "--stage",
            str(root / "stage"),
            "--snapshot",
            str(root / "snapshot"),
            "--origin",
            ORIGIN,
            "--course",
            f"lab={COURSE}",
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.stderr == ""
    for secret in (
        str(root),
        ORIGIN,
        COURSE,
        ASSIGNMENT,
        "950003",
        "960004",
        "fictional-private-marker",
        target()["key"],
        "a" * 64,
    ):
        assert secret not in result.stdout
    return result.returncode, json.loads(result.stdout)


def expect(root: Path, counts: dict[str, int], *args: str) -> None:
    posted, total = counts.get("VERIFIED_POSTED", 0), sum(counts.values())
    status = (
        "NO_TARGETS"
        if total == 0
        else ("VERIFIED_POSTED" if total == posted else "RECONCILE")
    )
    assert run(root, *args) == (
        int(posted != total),
        {
            "status": status,
            "targets": total,
            "verified_posted": posted,
            "state_counts": counts,
        },
    )


@pytest.mark.parametrize("archive", [False, True])
def test_verified_operator_readback_and_replay(tmp_path: Path, archive: bool) -> None:
    targets = [target()]
    stage(tmp_path, targets)
    snapshot(tmp_path, targets, archive=archive)
    for _ in range(2):
        expect(tmp_path, {"VERIFIED_POSTED": 1})


@pytest.fixture
def packet(tmp_path: Path) -> Path:
    stage(tmp_path, [target()])
    snapshot(tmp_path, [target()])
    return tmp_path


@pytest.mark.parametrize(
    ("change", "state"),
    [
        ({"excused": False}, "VERIFIED_POSTED"),
        ({"score": None, "entered_score": None}, "PENDING_ORIGINAL_GRADE"),
        ({"posted_at": None}, "GRADED_UNPOSTED"),
        ({"score": 12}, "HOLD_SCORE_CHANGED"),
        ({"entered_score": 12}, "HOLD_SCORE_CHANGED"),
        ({"entered_score": 19}, "HOLD_HIGHER_SCORE"),
        ({"score": 20}, "HOLD_HIGHER_SCORE"),
        ({"attempt": 2}, "HOLD_ATTEMPT_CHANGED"),
        ({"submitted_at": AFTER}, "HOLD_ATTEMPT_CHANGED"),
        ({"id": 970005}, "HOLD_SUBMISSION_BINDING"),
        ({"user_id": 980006}, "HOLD_SUBMISSION_BINDING"),
        ({"course_id": 990007}, "HOLD_SUBMISSION_BINDING"),
        ({"assignment_id": 990007}, "HOLD_ASSIGNMENT_EVIDENCE"),
        ({"excused": True}, "HOLD_EXCUSAL"),
        ({"excused": 0}, "HOLD_EXCUSAL"),
        ({"redo_request": True}, "HOLD_PROTECTED_STATUS"),
        ({"custom_grade_status_id": 77}, "HOLD_PROTECTED_STATUS"),
        ({"assignment_visible": False}, "HOLD_PROTECTED_STATUS"),
        ({"workflow_state": "submitted"}, "HOLD_GRADE_ATTEMPT"),
        ({"grade_matches_current_submission": False}, "HOLD_GRADE_ATTEMPT"),
        ({"posted_at": "2025-02-02T10:00:01Z"}, "HOLD_POSTING_TIME"),
        ({"posted_at": "invalid"}, "HOLD_POSTING_TIME"),
        ({"score": "NaN"}, "HOLD_INCOMPLETE_READBACK"),
        ({"score": "invalid"}, "HOLD_INCOMPLETE_READBACK"),
        ({"entered_score": True}, "HOLD_INCOMPLETE_READBACK"),
    ],
)
def test_submission_outcomes(packet: Path, change: Row, state: str) -> None:
    put(
        packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json",
        [{**submission(target()), **change}],
    )
    expect(packet, {state: 1})


def test_mixed_and_ambiguous_submission(packet: Path) -> None:
    first, second = target(), target(950008, 960009)
    stage(packet, [first, second])
    snapshot(packet, [first, second])
    put(
        packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json",
        [submission(first), submission(second), submission(second)],
    )
    expect(packet, {"VERIFIED_POSTED": 1, "HOLD_SUBMISSION_BINDING": 1})


def test_stage_baseline_protection(packet: Path) -> None:
    stage(packet, [{**target(), "current_canvas_score": "20"}])
    expect(packet, {"HOLD_HIGHER_SCORE": 1})
    stage(packet, [{**target(), "current_canvas_score": 6}])
    put(
        packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json",
        [{**submission(target()), "score": 6, "entered_score": 6}],
    )
    expect(packet, {"PENDING_ORIGINAL_GRADE": 1})


@pytest.mark.parametrize(
    ("name", "value", "state"),
    [
        ("lab-roster.private.json", [], "HOLD_ENROLLMENT"),
        (
            "lab-roster.private.json",
            [{**enrollment(target()), "enrollment_state": "inactive"}],
            "HOLD_ENROLLMENT",
        ),
        (
            "lab-assignments.private.json",
            [assignment(), assignment()],
            "HOLD_ASSIGNMENT_BINDING",
        ),
        (
            "lab-assignments.private.json",
            [{**assignment(), "html_url": "https://other.example.invalid"}],
            "HOLD_ASSIGNMENT_BINDING",
        ),
        (
            "lab-assignments.private.json",
            [{**assignment(), "points_possible": 25}],
            "HOLD_POINTS_CHANGED",
        ),
        (f"lab-{ASSIGNMENT}.private.json", [{}], "HOLD_ASSIGNMENT_EVIDENCE"),
        (
            f"lab-{ASSIGNMENT}.private.json",
            [{k: v for k, v in submission(target()).items() if k != "posted_at"}],
            "HOLD_INCOMPLETE_READBACK",
        ),
    ],
)
def test_evidence_bindings(packet: Path, name: str, value: object, state: str) -> None:
    put(packet / "snapshot" / name, value)
    expect(packet, {state: 1})


def test_scope_and_legacy_freshness(packet: Path) -> None:
    receipt = packet / "snapshot/get-receipt.safe.json"
    put(receipt, {"courses": 1, "scope_courses": ["foreign"], "at": FINISHED})
    assert run(packet)[0] == 2
    put(receipt, {"courses": 1, "started_at": SUBMITTED, "at": FINISHED})
    expect(packet, {"OBSERVATION_BEFORE_STAGE": 1})
    put(receipt, {"courses": 1, "at": FINISHED})
    expect(packet, {"VERIFIED_POSTED": 1})
    row = {**submission(target()), "posted_at": SUBMITTED}
    subs = packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json"
    put(subs, [row])
    expect(packet, {"OBSERVATION_INTERVAL_UNPROVEN": 1})
    put(subs, [{**row, "graded_at": AFTER}])
    expect(packet, {"VERIFIED_POSTED": 1})
    put(subs, [{**row, "graded_at": AFTER, "posted_at": None}])
    expect(packet, {"GRADED_UNPOSTED": 1})


def test_empty_stage(packet: Path) -> None:
    stage(packet, [])
    put(
        packet / "snapshot/get-receipt.safe.json",
        {"courses": 0, "scope_courses": [], "at": FINISHED},
    )
    expect(packet, {})


@pytest.mark.parametrize(
    ("filename", "value"),
    [
        (
            "verified.safe.json",
            {
                "workbook_verified": True,
                "all_existing_teacher_fields_preserved": True,
                "staged": True,
                "held": 1,
                "at": STAGED,
            },
        ),
        ("verified.safe.json", []),
        ("plan.private.json", {"targets": [target(), {**target(), "status": "HELD"}]}),
        ("staged-targets.private.json", [{**target(), "evidence_digest": "b" * 64}]),
        ("staged-targets.private.json", [{**target(), "score": 19}]),
        ("staged-targets.private.json", [{**target(), "course": "../lab"}]),
    ],
)
def test_invalid_stage(packet: Path, filename: str, value: object) -> None:
    put(packet / "stage" / filename, value)
    code, summary = run(packet)
    assert code == 2 and summary["status"] == "INVALID_INPUT"


@pytest.mark.skipif(
    not hasattr(os, "geteuid"),
    reason="Private receipt storage requires POSIX ownership",
)
def test_optional_private_receipt_is_immutable(packet: Path) -> None:
    out = packet / "receipts"
    out.mkdir(mode=0o700)
    for _ in range(2):
        expect(packet, {"VERIFIED_POSTED": 1}, "--out", str(out))
    files = list(out.glob("receipt-*.json"))
    assert len(files) == 1
    assert files[0].stat().st_mode & 0o077 == 0
    receipt = json.loads(files[0].read_bytes())
    assert receipt["members"] == [
        {
            "key": target()["key"],
            "evidence_digest": "a" * 64,
            "state": "VERIFIED_POSTED",
        }
    ]
    path = packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json"
    assert (
        receipt["snapshot_files_sha256"][path.name]
        == hashlib.sha256(path.read_bytes()).hexdigest()
    )
    files[0].write_text("conflict", encoding="utf-8")
    assert run(packet, "--out", str(out))[0] == 2
    assert files[0].read_text(encoding="utf-8") == "conflict"


def test_missing_assignment_evidence_is_local(packet: Path) -> None:
    first, second = target(), target(950008, 960009)
    second["assignment_id"] = "840012"
    second["key"] = hashlib.sha256(f"{COURSE}:840012:950008".encode()).hexdigest()[:16]
    stage(packet, [first, second])
    expect(packet, {"VERIFIED_POSTED": 1, "HOLD_ASSIGNMENT_EVIDENCE": 1})


def test_archive_receipts_and_course_origin(tmp_path: Path) -> None:
    stage(tmp_path, [target()])
    snapshot(tmp_path, [target()], archive=True)
    course_meta = tmp_path / "snapshot/lab/gradebook-verified.private.json"
    put(course_meta, {"origin": "https://foreign.example.invalid", "course_id": COURSE})
    expect(tmp_path, {"HOLD_COURSE_EVIDENCE": 1})
    put(course_meta, {"origin": ORIGIN, "course_id": COURSE})
    manifest = tmp_path / "snapshot/manifest.safe.json"
    put(
        manifest,
        {"capture_id": "snapshot", "started_at": SUBMITTED, "finished_at": FINISHED},
    )
    expect(tmp_path, {"OBSERVATION_BEFORE_STAGE": 1})
    put(
        manifest, {"capture_id": "other", "started_at": STAGED, "finished_at": FINISHED}
    )
    assert run(tmp_path)[0] == 2
    manifest.unlink()
    assert run(tmp_path)[0] == 2


def test_enrollment_identity(packet: Path) -> None:
    e = enrollment(target())
    roster = packet / "snapshot/lab-roster.private.json"
    put(roster, [{**e, "id": 5001}, {**e, "id": 5002}])
    expect(packet, {"HOLD_ENROLLMENT": 1})
    stage(packet, [{**target(), "enrollment_id": 5002}])
    expect(packet, {"VERIFIED_POSTED": 1})
    stage(packet, [{**target(), "enrollment_id": 5003}])
    expect(packet, {"HOLD_ENROLLMENT": 1})


def test_legacy_end_time_alone_cannot_date_pending_score(packet: Path) -> None:
    put(packet / "snapshot/get-receipt.safe.json", {"courses": 1, "at": FINISHED})
    sub = {
        **submission(target()),
        "score": None,
        "entered_score": None,
        "posted_at": None,
    }
    put(packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json", [sub])
    expect(packet, {"OBSERVATION_INTERVAL_UNPROVEN": 1})
    assert run(packet, "--course", "other=730099")[0] == 2


@pytest.mark.parametrize(
    "update",
    [
        {"status": "APPROVED"},
        {"attempt": True},
        {"submission_id": 0},
        {"score": 4},
        {"points_possible": True},
        {"score": 0, "points_possible": 0},
        {"current_canvas_score": "bad"},
        {"evidence_digest": int("1" * 64)},
        {"submitted_at": AFTER},
    ],
)
def test_invalid_target_even_when_plan_agrees(packet: Path, update: Row) -> None:
    stage(packet, [{**target(), **update}])
    assert run(packet)[0] == 2


def test_duplicate_stage_and_malformed_json(packet: Path) -> None:
    stage(packet, [target(), target()])
    assert run(packet)[0] == 2
    stage(packet, [target()])
    receipt = packet / "snapshot/get-receipt.safe.json"
    receipt.write_text(
        '{"courses":2,"courses":1,"at":"2025-02-02T10:00:00Z"}', encoding="utf-8"
    )
    assert run(packet)[0] == 2
    receipt.write_text("fictional-private-marker", encoding="utf-8")
    assert run(packet)[0] == 2


def test_invalid_operator_inputs_are_private(packet: Path) -> None:
    for args in (
        ("--course", "../lab=730099"),
        ("--course", f"other={COURSE}"),
        ("--origin", "https://fictional-private-marker@example.invalid"),
        ("--origin", "https://example.invalid:fictional-private-marker"),
        ("--fictional-private-marker",),
    ):
        code, result = run(packet, *args)
        assert code == 2 and result["status"] == "INVALID_INPUT"


def test_current_enrollment_and_submission_require_integral_ids(packet: Path) -> None:
    put(
        packet / "snapshot/lab-roster.private.json",
        [{**enrollment(target()), "user_id": float(target()["user_id"])}],
    )
    expect(packet, {"HOLD_ENROLLMENT": 1})
    put(packet / "snapshot/lab-roster.private.json", [enrollment(target())])
    sub = submission(target())
    put(
        packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json",
        [sub, {**sub, "user_id": 950008}],
    )
    expect(packet, {"HOLD_SUBMISSION_BINDING": 1})


def test_precision_and_future_grading_time(packet: Path) -> None:
    file = packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json"
    raw = json.dumps([submission(target())]).replace(
        '"entered_score": 18.0', '"entered_score": 18.0000000000000000001'
    )
    file.write_text(raw, encoding="utf-8")
    expect(packet, {"HOLD_HIGHER_SCORE": 1})
    put(file, [{**submission(target()), "graded_at": "2025-02-03T00:00:00Z"}])
    expect(packet, {"HOLD_GRADING_TIME": 1})


def test_extra_enrollment_binding_requires_plan_evidence(packet: Path) -> None:
    put(
        packet / "stage/staged-targets.private.json",
        [{**target(), "enrollment_id": 5002}],
    )
    assert run(packet)[0] == 2


def test_extreme_number_in_one_endpoint_is_held(packet: Path) -> None:
    path = packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json"
    raw = json.dumps([submission(target())]).replace(
        '"entered_score": 18.0', '"entered_score": 1e999999999999999999999999'
    )
    path.write_text(raw, encoding="utf-8")
    expect(packet, {"HOLD_ASSIGNMENT_EVIDENCE": 1})


def test_default_readback_leaves_packets_intact_and_uses_no_transport(
    packet: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    from canvas_mcp.gradebook.formative_posting import main

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Offline readback attempted network access")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)

    def files() -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in packet.rglob("*") if p.is_file()}

    original = files()
    assert (
        main(
            [
                "--stage",
                str(packet / "stage"),
                "--snapshot",
                str(packet / "snapshot"),
                "--origin",
                ORIGIN,
                "--course",
                f"lab={COURSE}",
            ]
        )
        == 0
    )
    assert files() == original


@pytest.mark.skipif(
    not hasattr(os, "geteuid"), reason="Receipt permissions require POSIX"
)
@pytest.mark.parametrize("mode", [0o500, 0o755])
def test_receipt_directory_permissions_are_preserved(packet: Path, mode: int) -> None:
    out = packet / "receipts"
    out.mkdir()
    out.chmod(mode)
    try:
        assert run(packet, "--out", str(out))[0] == 2
        assert out.stat().st_mode & 0o777 == mode
        assert list(out.iterdir()) == []
    finally:
        out.chmod(0o700)


@pytest.fixture
def receipt_dir(tmp_path: Path) -> Path:
    if not hasattr(os, "geteuid"):
        pytest.skip("Private receipt creation requires POSIX ownership")
    directory = tmp_path / "receipts"
    directory.mkdir(mode=0o700)
    return directory


def save_receipt(root: Path, out: Path) -> tuple[Path, Row]:
    code, posting = run(root, "--out", str(out))
    assert code in (0, 1)
    [receipt] = out.glob("receipt-*.json")
    return receipt, posting


@pytest.mark.parametrize("archive", [False, True])
@pytest.mark.parametrize("outcome", ["VERIFIED_POSTED", "RECONCILE", "NO_TARGETS"])
def test_audit_matches_saved_outcome(
    tmp_path: Path, receipt_dir: Path, archive: bool, outcome: str
) -> None:
    targets = [] if outcome == "NO_TARGETS" else [target()]
    if outcome == "RECONCILE":
        targets.append(target(950008, 960009))
    stage(tmp_path, targets)
    snapshot(tmp_path, targets, archive=archive)
    if outcome == "NO_TARGETS" and not archive:
        put(
            tmp_path / "snapshot/get-receipt.safe.json",
            {"at": FINISHED, "courses": 0, "scope_courses": []},
        )
    if outcome == "RECONCILE":
        name = (
            f"lab/submissions/{ASSIGNMENT}.private.json"
            if archive
            else f"lab-{ASSIGNMENT}.private.json"
        )
        put(
            tmp_path / "snapshot" / name,
            [submission(targets[0]), {**submission(targets[1]), "posted_at": None}],
        )
    path, posting = save_receipt(tmp_path, receipt_dir)
    assert posting["status"] == outcome
    for _ in range(2):
        assert run(tmp_path, "--audit-receipt", str(path)) == (
            0,
            {"status": "RECEIPT_MATCH", "posting": posting},
        )


@pytest.mark.parametrize(
    "name", ["stage/plan.private.json", "snapshot/lab-roster.private.json"]
)
def test_audit_detects_byte_change_with_same_result(
    packet: Path, receipt_dir: Path, name: str
) -> None:
    path, posting = save_receipt(packet, receipt_dir)
    evidence = packet / name
    evidence.write_bytes(evidence.read_bytes() + b"\n")
    assert run(packet, "--audit-receipt", str(path)) == (
        1,
        {"status": "RECEIPT_MISMATCH", "posting": posting},
    )


def test_audit_checks_receipt_identity_and_trusted_bindings(
    packet: Path, receipt_dir: Path
) -> None:
    path, _ = save_receipt(packet, receipt_dir)
    assert (
        run(
            packet,
            "--audit-receipt",
            str(path),
            "--origin",
            "https://other.example.invalid",
        )[0]
        != 0
    )
    assert run(packet, "--audit-receipt", str(path), "--course", "other=730099")[0] != 0
    raw = path.read_bytes()
    path.write_bytes(
        raw.replace(b'"schema_version": 1', b'"schema_version": 1, "schema_version": 1')
    )
    assert run(packet, "--audit-receipt", str(path))[0] == 2
    path.write_bytes(raw.replace(b'"schema_version": 1', b'"schema_version": true'))
    assert run(packet, "--audit-receipt", str(path))[0] == 2
    path.write_bytes(raw)
    path = path.rename(receipt_dir / ("receipt-" + "0" * 64 + ".json"))
    assert run(packet, "--audit-receipt", str(path))[0] == 2
    path.unlink()
    assert run(packet, "--audit-receipt", str(path))[0] == 2


def test_audit_and_output_are_exclusive_and_readonly(
    packet: Path, receipt_dir: Path
) -> None:
    path, posting = save_receipt(packet, receipt_dir)
    second = packet / "second"
    second.mkdir(mode=0o700)
    assert run(packet, "--out", str(second), "--audit-receipt", str(path))[0] == 2
    assert not list(second.iterdir())
    path.chmod(0o400)
    receipt_dir.chmod(0o500)

    def state() -> dict[Path, tuple[int, int, bytes | None]]:
        return {
            p: (
                p.stat().st_mode,
                p.stat().st_mtime_ns,
                p.read_bytes() if p.is_file() else None,
            )
            for p in packet.rglob("*")
        }

    try:
        before = state()
        assert run(packet, "--audit-receipt", str(path)) == (
            0,
            {"status": "RECEIPT_MATCH", "posting": posting},
        )
        assert state() == before
        evidence = packet / "stage/plan.private.json"
        evidence.write_bytes(evidence.read_bytes() + b"\n")
        changed = state()
        assert run(packet, "--audit-receipt", str(path))[0] == 1
        assert state() == changed
    finally:
        receipt_dir.chmod(0o700)


def test_audit_rejects_missing_evidence_even_if_original_was_held(
    packet: Path, receipt_dir: Path
) -> None:
    (packet / "snapshot/lab-assignments.private.json").unlink()
    path, posting = save_receipt(packet, receipt_dir)
    assert posting["status"] == "RECONCILE"
    assert run(packet, "--audit-receipt", str(path))[0] == 2


def test_audit_accepts_only_regular_receipt_files(
    packet: Path, receipt_dir: Path
) -> None:
    path, _ = save_receipt(packet, receipt_dir)
    alias = packet / "alias"
    alias.symlink_to(receipt_dir, target_is_directory=True)
    assert run(packet, "--audit-receipt", str(alias / path.name))[0] == 2
    other = path.rename(receipt_dir / "original")
    path.symlink_to(other)
    assert run(packet, "--audit-receipt", str(path))[0] == 2
    path.unlink()
    path.mkdir()
    assert run(packet, "--audit-receipt", str(path))[0] == 2
    path.rmdir()
    os.mkfifo(path, 0o600)
    assert run(packet, "--audit-receipt", str(path))[0] == 2


def test_audit_compares_the_entire_receipt_and_uses_only_operator_inputs(
    packet: Path, receipt_dir: Path
) -> None:
    from canvas_mcp.gradebook.model import digest

    path, posting = save_receipt(packet, receipt_dir)
    saved = json.loads(path.read_bytes())
    saved["stage_files_sha256"]["fictional-unused.private.json"] = "f" * 64
    put(path, saved)
    assert run(packet, "--audit-receipt", str(path))[0] == 2
    renamed = path.rename(receipt_dir / f"receipt-{digest(saved)}.json")
    assert run(packet, "--audit-receipt", str(renamed)) == (
        1,
        {"status": "RECEIPT_MISMATCH", "posting": posting},
    )


def test_audit_matches_a_pending_only_receipt(packet: Path, receipt_dir: Path) -> None:
    sub = {**submission(target()), "score": None, "entered_score": None}
    put(packet / "snapshot" / f"lab-{ASSIGNMENT}.private.json", [sub])
    path, posting = save_receipt(packet, receipt_dir)
    assert posting["state_counts"] == {"PENDING_ORIGINAL_GRADE": 1}
    assert run(packet, "--audit-receipt", str(path)) == (
        0,
        {"status": "RECEIPT_MATCH", "posting": posting},
    )
