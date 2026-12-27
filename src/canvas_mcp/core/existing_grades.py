"""Read current submissions before general-purpose grading.

Adapted from the upstream grade preflight. This fork never treats a grade as
a placeholder. These tools have no reviewed replacement or attempt argument,
so keep later attempts and ambiguous records for the teacher's scoped route.
The check is a snapshot, not a conditional PUT or a delivery receipt.
"""

import math
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from typing import Any

from .anonymization import scrub_free_text
from .client import SubmissionCommentCheck, fetch_all_paginated_results
from .validation import coerce_canvas_id

# Canvas limits student_ids[] independently of response pagination.
STUDENTS_PER_READ = 100
MAX_GRADE_CONCURRENCY = 5
UNCONFIRMED_GRADE = (
    "Error: UNKNOWN. Canvas may have saved the grade or comment. "
    "Reconcile the submission before any further action. Do not replay."
)


def valid_points(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def valid_grade(value: Any) -> bool:
    """Canvas supports numeric grades, percentages, letters and grading schemes."""
    if not isinstance(value, str):
        return valid_points(value)
    text = value.strip()
    if not text or text.casefold() in {"ex", "excused", "none", "null", "true", "false"}:
        return False
    try:
        return valid_points(float(text.removesuffix("%")))
    except ValueError:
        # Preserve named grades such as "A-", "complete" or a grading scheme.
        return text[0].isalpha() and text.isprintable() and "%" not in text


def _matches_requested(grade: Any, row: dict[str, Any], points_possible: float | None) -> bool:
    # Numeric requests are points, even when Canvas renders a different
    # grading scheme. Compare percentages against the verified point value.
    expected = str(grade).strip()
    observed = str(row.get("grade", "")).strip()
    try:
        if expected.endswith("%"):
            if points_possible is None:
                return False
            points = Decimal(expected[:-1]) * Decimal(str(points_possible)) / 100
            return points == Decimal(str(row["score"]))
        return Decimal(expected) == Decimal(str(row.get("score")))
    except InvalidOperation:
        return expected.casefold() == observed.casefold()


def _same_assignment(row: Any, course_id: str | int, assignment_id: str) -> bool:
    expected_course = _id(course_id)
    expected_assignment = _id(assignment_id)
    return (
        expected_course is not None and expected_assignment is not None
        and isinstance(row, dict)
        and "error" not in row
        and _id(row.get("id")) == expected_assignment
        and _id(row.get("course_id")) == expected_course
    )


def supported_assignment(row: Any, course_id: str | int, assignment_id: str) -> bool:
    """A group-wide grade could affect students outside the checked target set."""
    return (
        _same_assignment(row, course_id, assignment_id)
        and "group_category_id" in row and row["group_category_id"] is None
        and row.get("has_sub_assignments", False) is False
        and row.get("moderated_grading") is False
        and row.get("anonymous_grading") is False
        and row.get("published") is True
    )


def _id(value: object) -> str | None:
    """Compare numeric aliases without changing the caller's original ID."""
    if not isinstance(value, (str, int)) or coerce_canvas_id(value) != str(value):
        return None
    return str(value).lstrip("0") or None


def _ungraded_first_attempt(row: dict[str, Any]) -> bool:
    # Missing fields cannot establish an empty grade. Even a machine-entered
    # zero, an old attempt's grade or a nonnumeric grade requires review.
    return (
        "error" not in row
        and row.get("workflow_state") == "submitted"
        and type(row.get("attempt")) is int and row["attempt"] == 1
        and row.get("excused") is False
        and "score" in row and row["score"] is None
        and "grade" in row and row["grade"] is None
        and row.get("grade_matches_current_submission", True) is True
        and row.get("assignment_visible", True) is True
        and row.get("in_closed_grading_period", False) is False
        and row.get("redo_request", False) is False
        and row.get("rubric_assessment") in (None, {})
        and row.get("full_rubric_assessment") in (None, {})
        and all(row.get(key) is None for key in (
            "entered_score", "entered_grade", "graded_at", "grader_id", "posted_at", "custom_grade_status_id",
        ))
    )


def _hold_reason(
    row: dict[str, Any], course_id: str | int, assignment_id: str,
    points_possible: float | None, comment: str | None,
) -> str | None:
    """Describe the first failed check for a uniquely matched target."""
    if not supported_assignment(row.get("assignment"), course_id, assignment_id):
        return "Review assignment identity or unsupported grading settings."
    if points_possible is not None:
        available = row["assignment"].get("points_possible")
        if not valid_points(available) or available != points_possible:
            return "Review missing or changed assignment points before grading percentages."
    if comment is not None:
        history = row.get("submission_comments")
        if not isinstance(history, list) or any(
            not isinstance(entry, dict) or not isinstance(entry.get("comment"), str)
            # Redacted history cannot exclude a duplicate if the scrubbed texts coincide.
            or scrub_free_text(entry["comment"].strip()) == scrub_free_text(comment.strip())
            for entry in history
        ):
            return "Review missing or possibly duplicated submission feedback."
    if not _ungraded_first_attempt(row):
        return "Review the submission. An ungraded, non-excused first attempt was not confirmed."
    return None


async def grade_preflight(
    course_id: str | int, assignment_id: str, user_ids: list[str],
    comments: dict[str, str] | None = None, *, points_possible: float | None = None,
    position_offset: int = 0,
) -> str | None:
    """Report positions only after the complete target set has been reconciled.

    A per-batch recheck passes the count of preceding requests. Positions refer
    to the original input order, independent of Canvas pagination or row order.
    """
    assignment = _id(assignment_id)
    keys = [_id(uid) for uid in user_ids]
    if not assignment or not keys or None in keys or len(set(keys)) != len(keys):
        return "Review invalid or duplicate grading targets."

    holds: dict[str, list[int]] = {}
    for start in range(0, len(user_ids), STUDENTS_PER_READ):
        group = user_ids[start:start + STUDENTS_PER_READ]
        pending = {
            uid: position for position, uid in enumerate(
                keys[start:start + STUDENTS_PER_READ], start=position_offset + start + 1,
            )
        }
        includes = ["visibility", "rubric_assessment", "assignment"]
        if comments:
            includes.append("submission_comments")
        try:
            rows = await fetch_all_paginated_results(
                f"/courses/{course_id}/students/submissions",
                {"assignment_ids[]": [assignment_id], "student_ids[]": group,
                 "per_page": 100, "include[]": includes},
            )
        except Exception:
            rows = None
        if not isinstance(rows, list):
            return "Review the current submissions. Canvas could not provide a complete read."
        for row in rows:
            if not isinstance(row, dict) or _id(row.get("assignment_id")) != assignment:
                return "Review the unexpected submission or assignment."
            if "course_id" in row and (
                _id(course_id) is None or _id(row["course_id"]) != _id(course_id)
            ):
                return "Review the unexpected course in the submission."
            uid = _id(row.get("user_id"))
            if uid is None or uid not in pending:
                return "Review the unexpected or duplicate submission."
            if "error" in row or not _same_assignment(row.get("assignment"), course_id, assignment_id):
                return "Review the incomplete submission or unexpected assignment identity."
            position = pending.pop(uid)
            reason = _hold_reason(
                row, course_id, assignment_id, points_possible, comments.get(uid) if comments else None,
            )
            if reason:
                holds.setdefault(reason, []).append(position)
        if pending:
            return "Review the missing submissions. Canvas did not return every target."

    if not holds:
        return None
    lines = []
    for reason, positions in sorted(holds.items(), key=lambda item: min(item[1])):
        label = "position" if len(positions) == 1 else "positions"
        numbers = ", ".join(map(str, sorted(positions)))
        lines.append(f"Held request {label} {numbers}. {reason}")
    return "\n".join(lines)


async def grade_readback(
    request: Callable[..., Awaitable[Any]], course_id: str | int, assignment_id: str, user_id: str,
    response: dict[str, Any], comment: str | None = None, *, requested_grade: Any = None,
    points_possible: float | None = None,
) -> bool:
    """Verify the exact first attempt after one PUT. Never repeat a write."""
    try:
        check = SubmissionCommentCheck(comment) if comment else None
        row = await request(
            "get", f"/courses/{course_id}/assignments/{assignment_id}/submissions/{user_id}",
            params={"include[]": ["submission_comments"]} if comment else None,
            _comment_check=check,
        )
        if not isinstance(row, dict) or "error" in row:
            return False
        for key, value in (("assignment_id", assignment_id), ("user_id", user_id)):
            if _id(row.get(key)) != _id(value) or _id(response.get(key, value)) != _id(value):
                return False
        for item in (row, response):
            if (
                _id(item.get("course_id", course_id)) != _id(course_id)
                or type(item.get("attempt", 1)) is not int or item.get("attempt", 1) != 1
                or item.get("grade_matches_current_submission", True) is not True
                or item.get("excused", False) is not False
                or not valid_points(item.get("score"))
            ):
                return False
        if check is not None and not check.verified:
            return False
        return (
            "attempt" in row
            and (requested_grade is None or _matches_requested(requested_grade, row, points_possible))
            and valid_grade(row.get("grade")) and row["grade"] == response.get("grade")
            and row["score"] == response["score"]
        )
    except Exception:
        return False
