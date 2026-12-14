import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from canvas_mcp.gradebook.formative_posting import InvalidPacket
from canvas_mcp.gradebook.google_assignments_return import CONTRACT, evaluate, main

ORIGIN = "https://canvas.example.test"
PLACEMENT_URL = "https://assignments.google.com/lti/a/example"
PLACEMENT = hashlib.sha256(PLACEMENT_URL.encode()).hexdigest()
MATERIAL = "b" * 64
SUBMITTED = "2026-12-04T21:50:00Z"
OWNER_READ = "2026-12-04T22:00:00Z"
GOOGLE_READ = "2026-12-04T22:01:00Z"
BEFORE = "2026-12-04T22:02:00Z"
INTENT = "2026-12-04T22:03:00Z"
RETURN = "2026-12-04T22:04:00Z"
READBACK = "2026-12-04T22:05:00Z"
SCOPE = {
    "course_id": 110,
    "assignment_id": 20,
    "user_id": 30,
    "submission_id": 40,
    "attempt": 2,
}


def packet(*, phase: str = "NO_PRIOR_INTENT", result: bool = False) -> dict[str, Any]:
    row = {
        "id": 40,
        "assignment_id": 20,
        "user_id": 30,
        "attempt": 2,
        "submission_type": "external_tool",
        "submitted_at": SUBMITTED,
        "assignment_visible": True,
        "late": True,
        "late_policy_status": None,
        "missing": False,
        "redo_request": False,
        "custom_grade_status_id": None,
        "points_deducted": 0,
        "excused": None,
        "submission_comments": [],
        "score": None,
        "entered_score": None,
        "posted_at": None,
        "graded_at": None,
        "workflow_state": "submitted",
        "grade_matches_current_submission": True,
    }
    url = f"{ORIGIN}/api/v1/courses/110/assignments/20/submissions/30"
    value = {
        "contract": CONTRACT,
        "canvas_origin": ORIGIN,
        "target": {
            **SCOPE,
            "submitted_at": SUBMITTED,
            "material_version_ref": MATERIAL,
            "score": "40",
            "points_possible": "40.0",
        },
        "owner_observation": {
            "course_id": "110",
            "assignment_id": 20,
            "grading_owner": "GOOGLE_ASSIGNMENTS",
            "source": "SAVED_INSTRUCTOR_LTI_SETTINGS",
            "placement_url": PLACEMENT_URL,
            "placement_ref": PLACEMENT,
            "points_possible": 40,
            "observed_at": OWNER_READ,
        },
        "canvas_before": {"request_url": url, "observed_at": BEFORE, "submission": row},
        "google_before": {
            **SCOPE,
            "placement_ref": PLACEMENT,
            "material_version_ref": MATERIAL,
            "state": "TURNED_IN",
            "feedback_status": "NONE",
            "score": None,
            "points_possible": 40,
            "provider_turned_in_at": SUBMITTED,
            "canvas_submitted_at": SUBMITTED,
            "observed_at": GOOGLE_READ,
        },
        "journal": {"phase": phase},
    }
    if phase != "NO_PRIOR_INTENT":
        value["journal"].update(
            **SCOPE,
            canvas_origin=ORIGIN,
            canvas_submitted_at=SUBMITTED,
            channel="GOOGLE_ASSIGNMENTS_RETURN_SCORE_ONLY",
            placement_ref=PLACEMENT,
            material_version_ref=MATERIAL,
            points_possible=40,
            approval_ref="c" * 64,
            intent_ref="d" * 64,
            intent_at=INTENT,
            score=40,
        )
    if phase == "RETURN_ACKNOWLEDGED":
        value["journal"].update(acknowledged_at=RETURN, acknowledgement_ref="e" * 64)
    if result:
        value["canvas_after"] = {
            "request_url": url,
            "observed_at": READBACK,
            "submission": {
                **row,
                "excused": False,
                "score": 40,
                "entered_score": "40.00",
                "posted_at": RETURN,
                "graded_at": RETURN,
                "workflow_state": "graded",
            },
        }
    return value


def test_exact_ungraded_preview_has_no_action_or_authority() -> None:
    assert evaluate(packet()) == {
        "disposition": "PREVIEW_ONLY",
        "provider": "NOT_ESTABLISHED",
        "canvas": "NOT_CHECKED",
    }


@pytest.mark.parametrize(
    "mode,url,expected",
    [
        (
            "CANVAS_SPEEDGRADER",
            "https://assignments.google.com/lti/a/example",
            "USE_STANDARD_SPEEDGRADER_REVIEW",
        ),
        (
            "UNKNOWN",
            "https://assignments.google.com/lti/a/example",
            "HOLD_GRADING_OWNER",
        ),
        ("GOOGLE_ASSIGNMENTS", "https://example.test/edpuzzle", "HOLD_GRADING_OWNER"),
        (
            "GOOGLE_ASSIGNMENTS",
            "https://assignments.google.com.fake.test/lti/a/example",
            "HOLD_GRADING_OWNER",
        ),
        (
            "GOOGLE_ASSIGNMENTS",
            "https://someone@assignments.google.com/lti/a/example",
            "HOLD_GRADING_OWNER",
        ),
    ],
)
def test_routing_depends_on_saved_owner_not_external_tool_name(
    mode: str, url: str, expected: str
) -> None:
    value = packet()
    value["owner_observation"].update(
        grading_owner=mode,
        placement_url=url,
        placement_ref=hashlib.sha256(url.encode()).hexdigest(),
    )
    assert evaluate(value)["disposition"] == expected


@pytest.mark.parametrize(
    "field,changed",
    [
        ("attempt", 3),
        ("user_id", 32),
        ("placement_ref", "c" * 64),
        ("feedback_status", "DRAFT"),
        ("material_version_ref", None),
        ("material_version_ref", "a" * 64),
        ("points_possible", 50),
        ("canvas_submitted_at", "2026-12-04T21:49:55Z"),
    ],
)
def test_preflight_requires_current_google_turn_in(field: str, changed: Any) -> None:
    value = packet()
    value["google_before"][field] = changed
    assert evaluate(value)["disposition"] == "HOLD_GOOGLE_TURN_IN"


def test_already_current_and_nonblank_are_distinct() -> None:
    value = packet()
    value["google_before"].update(state="RETURNED", score=40)
    base = value["canvas_before"]["submission"]
    base.update(
        score=40,
        entered_score=40,
        posted_at=SUBMITTED,
        graded_at=SUBMITTED,
        workflow_state="graded",
    )
    assert evaluate(value)["disposition"] == "ALREADY_CURRENT_NO_SEND"
    base["score"] = 45
    assert evaluate(value)["disposition"] == "HOLD_NONBLANK_OR_CHANGED"


@pytest.mark.parametrize("field", ["posted_at", "graded_at"])
def test_already_current_requires_posting_and_grading_on_this_attempt(
    field: str,
) -> None:
    value = packet()
    value["google_before"].update(state="RETURNED", score=40)
    row = value["canvas_before"]["submission"]
    row.update(
        score=40,
        entered_score=40,
        posted_at=SUBMITTED,
        graded_at=SUBMITTED,
        workflow_state="graded",
    )
    row[field] = "2026-12-03T21:50:00Z"
    assert evaluate(value)["disposition"] == "HOLD_NONBLANK_OR_CHANGED"


@pytest.mark.parametrize(
    "field,changed",
    [
        ("canvas_origin", "https://other.example.test"),
        ("canvas_submitted_at", GOOGLE_READ),
        ("points_possible", 100),
        ("material_version_ref", "a" * 64),
        ("material_version_ref", None),
    ],
)
def test_intent_must_match_the_reviewed_target(field: str, changed: Any) -> None:
    value = packet(phase="RETURN_ACKNOWLEDGED", result=True)
    value["journal"][field] = changed
    with pytest.raises(InvalidPacket, match="original exact"):
        evaluate(value)


@pytest.mark.parametrize("owner", ["GOOGLE_ASSIGNMENTS", "CANVAS_SPEEDGRADER"])
@pytest.mark.parametrize(
    "field", ["intent_ref", "intent_at", "acknowledgement_ref", "acknowledged_at"]
)
def test_existing_action_evidence_precludes_no_intent_routing(
    owner: str, field: str
) -> None:
    value = packet()
    value["journal"][field] = INTENT if field.endswith("_at") else "d" * 64
    value["owner_observation"]["grading_owner"] = owner
    assert evaluate(value)["disposition"] == "RECONCILE_NO_REPLAY"


def test_acknowledgement_and_exact_canvas_readback_both_required() -> None:
    assert evaluate(packet(phase="RETURN_ACKNOWLEDGED")) == {
        "disposition": "RECONCILE_NO_REPLAY",
        "provider": "RETURN_ACKNOWLEDGED",
        "canvas": "READBACK_PENDING",
    }
    assert evaluate(packet(phase="RETURN_ACKNOWLEDGED", result=True)) == {
        "disposition": "VERIFIED_POSTED",
        "provider": "RETURN_ACKNOWLEDGED",
        "canvas": "EXACT_POSTED",
    }
    assert evaluate(packet(phase="SEND_UNKNOWN", result=True)) == {
        "disposition": "RECONCILE_NO_REPLAY",
        "provider": "SEND_UNKNOWN_NO_REPLAY",
        "canvas": "EXACT_POSTED",
    }
    assert (
        evaluate(packet(phase="INTENT_RECORDED"))["disposition"]
        == "RECONCILE_NO_REPLAY"
    )


@pytest.mark.parametrize(
    "field,changed,expected",
    [
        ("entered_score", "39", "SCORE_OR_POSTING_MISMATCH"),
        ("score", "39", "SCORE_OR_POSTING_MISMATCH"),
        ("posted_at", None, "SCORE_OR_POSTING_MISMATCH"),
        ("posted_at", "2026-12-04T21:59:00Z", "SCORE_OR_POSTING_MISMATCH"),
        ("late", False, "STATUS_OR_COMMENTS_CHANGED"),
        ("late_policy_status", "late", "STATUS_OR_COMMENTS_CHANGED"),
        (
            "submission_comments",
            [{"id": 1, "comment": "private"}],
            "STATUS_OR_COMMENTS_CHANGED",
        ),
    ],
)
def test_readback_preserves_grade_conditions(
    field: str, changed: Any, expected: str
) -> None:
    value = packet(phase="RETURN_ACKNOWLEDGED", result=True)
    value["canvas_after"]["submission"][field] = changed
    assert evaluate(value) == {
        "disposition": "RECONCILE_NO_REPLAY",
        "provider": "RETURN_ACKNOWLEDGED",
        "canvas": expected,
    }


@pytest.mark.parametrize(
    "field,changed",
    [
        ("id", 42),
        ("attempt", 3),
        ("submitted_at", INTENT),
        ("assignment_id", 21),
        ("excused", True),
        ("missing", True),
        ("assignment_visible", False),
    ],
)
def test_destination_change_cannot_reconcile_as_success(
    field: str, changed: Any
) -> None:
    value = packet(phase="RETURN_ACKNOWLEDGED", result=True)
    value["canvas_after"]["submission"][field] = changed
    with pytest.raises(InvalidPacket):
        evaluate(value)


def test_wrong_course_and_missing_authentication_reference_cannot_succeed() -> None:
    value = packet(phase="RETURN_ACKNOWLEDGED", result=True)
    value["canvas_after"]["request_url"] = value["canvas_after"]["request_url"].replace(
        "/110/", "/111/"
    )
    with pytest.raises(InvalidPacket, match="scope"):
        evaluate(value)
    value = packet(phase="RETURN_ACKNOWLEDGED", result=True)
    value["journal"].pop("approval_ref")
    with pytest.raises(InvalidPacket, match="original exact"):
        evaluate(value)


def test_acknowledgement_is_not_synthesized_from_a_grade() -> None:
    value = packet(phase="RETURN_ACKNOWLEDGED", result=True)
    value["journal"].pop("acknowledgement_ref")
    with pytest.raises(InvalidPacket, match="original acknowledgement"):
        evaluate(value)


@pytest.mark.skipif(
    not all(getattr(os, name, None) for name in ("O_NOFOLLOW", "O_NONBLOCK", "getuid")),
    reason="requires POSIX owner-only file flags",
)
def test_cli_reports_only_codes_and_rejects_nonprivate_input(
    tmp_path: Path, capsys: Any
) -> None:
    value = packet(phase="RETURN_ACKNOWLEDGED", result=True)
    path = tmp_path / "private-packet.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    path.chmod(0o644)
    assert main([str(path)]) == 2
    assert "INVALID_INPUT_NO_ACTION" in capsys.readouterr().out
    path.chmod(0o600)
    assert main([str(path)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary == {
        "disposition": "VERIFIED_POSTED",
        "provider": "RETURN_ACKNOWLEDGED",
        "canvas": "EXACT_POSTED",
    }
    value["requested_action"] = "SCORE_AND_FEEDBACK"
    path.write_text(json.dumps(value), encoding="utf-8")
    assert main([str(path)]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "disposition": "RECONCILE_NO_REPLAY",
        "provider": "SEPARATE_FEEDBACK_REVIEW_REQUIRED",
        "canvas": "NOT_CHECKED",
    }
    link = tmp_path / "symlink"
    link.symlink_to(path)
    assert main([str(link)]) == 2
    assert "INVALID_INPUT_NO_ACTION" in capsys.readouterr().out


def test_cli_fails_closed_without_nofollow(
    tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "private-packet.json"
    path.write_text(json.dumps(packet()), encoding="utf-8")
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    assert main([str(path)]) == 2
    assert (
        json.loads(capsys.readouterr().out)["disposition"] == "INVALID_INPUT_NO_ACTION"
    )


def test_reconfigured_placement_cannot_route_around_an_uncertain_send() -> None:
    value = packet(phase="SEND_UNKNOWN", result=True)
    value["owner_observation"]["grading_owner"] = "CANVAS_SPEEDGRADER"
    assert evaluate(value) == {
        "disposition": "RECONCILE_NO_REPLAY",
        "provider": "PRIOR_INTENT_OWNER_CHANGED",
        "canvas": "NOT_CHECKED",
    }


@pytest.mark.parametrize(
    ("phase", "expected"),
    [
        ("NO_PRIOR_INTENT", "HOLD_UNSUPPORTED_RELEASE_ACTION"),
        ("INTENT_RECORDED", "RECONCILE_NO_REPLAY"),
        ("SEND_UNKNOWN", "RECONCILE_NO_REPLAY"),
        ("RETURN_ACKNOWLEDGED", "RECONCILE_NO_REPLAY"),
    ],
)
@pytest.mark.parametrize(
    "action", ["GOOGLE_ASSIGNMENTS_RETURN_FEEDBACK_ONLY", "SCORE_AND_FEEDBACK", None]
)
def test_score_only_checker_rejects_other_actions(
    phase: str, expected: str, action: str | None
) -> None:
    value = packet(phase=phase, result=phase == "RETURN_ACKNOWLEDGED")
    value["requested_action"] = action
    assert evaluate(value) == {
        "disposition": expected,
        "provider": "SEPARATE_FEEDBACK_REVIEW_REQUIRED",
        "canvas": "NOT_CHECKED",
    }


def test_explicit_score_only_preserves_the_v1_default() -> None:
    for value in (packet(), packet(phase="RETURN_ACKNOWLEDGED", result=True)):
        assert evaluate(
            {**value, "requested_action": "GOOGLE_ASSIGNMENTS_RETURN_SCORE_ONLY"}
        ) == evaluate(value)


def test_conflicting_journal_precedes_action_and_placement_routing() -> None:
    value = packet()
    value["requested_action"] = "SCORE_AND_FEEDBACK"
    value["journal"]["intent_ref"] = "d" * 64
    value["owner_observation"]["grading_owner"] = "CANVAS_SPEEDGRADER"
    assert evaluate(value)["provider"] == "CONFLICTING_JOURNAL"


def test_unsupported_action_cannot_route_to_speedgrader() -> None:
    value = packet()
    value["owner_observation"]["grading_owner"] = "CANVAS_SPEEDGRADER"
    assert evaluate(value)["disposition"] == "USE_STANDARD_SPEEDGRADER_REVIEW"
    value["requested_action"] = "SCORE_AND_FEEDBACK"
    assert evaluate(value)["disposition"] == "HOLD_UNSUPPORTED_RELEASE_ACTION"
