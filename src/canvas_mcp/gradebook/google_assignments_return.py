"""Offline comparison for one instructor-verified Google Assignments Return.

No browser, provider, Canvas or writer clients. Inputs are independently
collected owner evidence, not self-authenticating approval or a send plan.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .formative_posting import (
    InvalidPacket,
    _id,
    _origin,
    _points,
    _reject_constant,
    _time,
    _unique_fields,
)

CONTRACT = "GOOGLE_ASSIGNMENTS_RETURN_V1"
SCORE_ONLY = "GOOGLE_ASSIGNMENTS_RETURN_SCORE_ONLY"
GUARDED = (
    "assignment_visible",
    "custom_grade_status_id",
    "late",
    "late_policy_status",
    "missing",
    "points_deducted",
    "redo_request",
    "submission_comments",
)
RETURNED = "RETURN_ACKNOWLEDGED"


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InvalidPacket("Expected a record.")
    return value


def _scope(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        _id(row.get(k))
        for k in ("course_id", "assignment_id", "user_id", "submission_id", "attempt")
    )


def _ref(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def _placement(value: Any) -> bool:
    try:
        u = urlsplit(value) if isinstance(value, str) else None
        return (
            u is not None
            and u.scheme == "https"
            and u.hostname == "assignments.google.com"
            and u.username is None
            and u.password is None
            and u.port in (None, 443)
            and u.path.startswith("/lti/a/")
            and len(u.path) > len("/lti/a/")
        )
    except ValueError:
        return False


def _result(
    disposition: str, *, provider: str = "NOT_ESTABLISHED", canvas: str = "NOT_CHECKED"
) -> dict[str, str]:
    return {"disposition": disposition, "provider": provider, "canvas": canvas}


def _canvas(
    value: Any, origin: str, scope: tuple[str, ...], submitted_at: datetime
) -> tuple[dict[str, Any], datetime]:
    capture = _object(value)
    row = _object(capture.get("submission"))
    cid, aid, uid, sid, attempt = scope
    observed = _time(capture.get("observed_at"))
    if (
        capture.get("request_url")
        != f"{origin}/api/v1/courses/{cid}/assignments/{aid}/submissions/{uid}"
        or (
            _id(row.get("assignment_id")),
            _id(row.get("user_id")),
            _id(row.get("id")),
            _id(row.get("attempt")),
        )
        != (aid, uid, sid, attempt)
        or row.get("submission_type") != "external_tool"
        or _time(row.get("submitted_at")) != submitted_at
        or observed is None
        or observed < submitted_at
    ):
        raise InvalidPacket("Canvas capture scope or attempt does not match.")
    if (
        not set(
            GUARDED + ("excused", "score", "entered_score", "posted_at", "graded_at")
        )
        <= row.keys()
        or row["assignment_visible"] is not True
        or row["excused"] is not None
        and row["excused"] is not False
        or type(row["late"]) is not bool
        or row["missing"] is not False
        or row["redo_request"] is not False
        or row["custom_grade_status_id"] is not None
        or row["points_deducted"] is not None
        and _points(row["points_deducted"]) != 0
        or not isinstance(row["submission_comments"], list)
        or row.get("grade_matches_current_submission") is not True
    ):
        raise InvalidPacket("Protected or incomplete Canvas capture.")
    return row, observed


def _current(
    row: dict[str, Any], score: Decimal, earliest: datetime, observed_at: datetime
) -> bool:
    posted, graded = _time(row.get("posted_at")), _time(row.get("graded_at"))
    return (
        _points(row.get("score")) == _points(row.get("entered_score")) == score
        and row.get("workflow_state") == "graded"
        and posted is not None
        and graded is not None
        and earliest <= min(posted, graded)
        and max(posted, graded) <= observed_at
    )


def evaluate(packet: dict[str, Any]) -> dict[str, str]:
    """Compare trusted private observations; never grant or recommend a send."""
    if packet.get("contract") != CONTRACT or not isinstance(
        packet.get("canvas_origin"), str
    ):
        raise InvalidPacket("Invalid Return packet contract.")
    origin = _origin(packet["canvas_origin"])
    target = _object(packet.get("target"))
    scope = _scope(target)
    submitted = _time(target.get("submitted_at"))
    score, maximum = (
        _points(target.get("score")),
        _points(target.get("points_possible")),
    )
    if (
        not all(scope)
        or submitted is None
        or score is None
        or maximum is None
        or maximum <= 0
        or score > maximum
    ):
        raise InvalidPacket("Invalid target, attempt or grade.")
    cid, aid = scope[:2]
    # Prior intent takes precedence over routing, including a placement later
    # switched to SpeedGrader. A second channel is not a recovery route.
    journal = _object(packet.get("journal"))
    phase = journal.get("phase")
    if phase not in ("NO_PRIOR_INTENT", "INTENT_RECORDED", "SEND_UNKNOWN", RETURNED):
        raise InvalidPacket("Unknown private case history.")
    no_prior_intent = phase == "NO_PRIOR_INTENT"
    if no_prior_intent and any(
        journal.get(field) is not None
        for field in (
            "intent_ref",
            "intent_at",
            "acknowledgement_ref",
            "acknowledged_at",
        )
    ):
        return _result("RECONCILE_NO_REPLAY", provider="CONFLICTING_JOURNAL")
    # Feedback releases have their own authorization. The score-only checker
    # must not turn a future/foreign feedback intent into a grade preview.
    if packet.get("requested_action", SCORE_ONLY) != SCORE_ONLY:
        return _result(
            "HOLD_UNSUPPORTED_RELEASE_ACTION"
            if no_prior_intent
            else "RECONCILE_NO_REPLAY",
            provider="SEPARATE_FEEDBACK_REVIEW_REQUIRED",
        )
    owner_hold = (
        _result("HOLD_GRADING_OWNER")
        if no_prior_intent
        else _result("RECONCILE_NO_REPLAY", provider="PRIOR_INTENT_OWNER_CHANGED")
    )

    owner = _object(packet.get("owner_observation"))
    mode = owner.get("grading_owner")
    placement = owner.get("placement_ref")
    placement_url = owner.get("placement_url")
    owner_at = _time(owner.get("observed_at"))
    if (
        owner.get("source") != "SAVED_INSTRUCTOR_LTI_SETTINGS"
        or (_id(owner.get("course_id")), _id(owner.get("assignment_id"))) != (cid, aid)
        or not isinstance(placement_url, str)
        or not _placement(placement_url)
        or placement != hashlib.sha256(placement_url.encode()).hexdigest()
        or _points(owner.get("points_possible")) != maximum
        or owner_at is None
    ):
        return owner_hold
    if mode == "CANVAS_SPEEDGRADER" and no_prior_intent:
        return _result("USE_STANDARD_SPEEDGRADER_REVIEW")
    if mode != "GOOGLE_ASSIGNMENTS":
        return owner_hold

    before, before_at = _canvas(packet.get("canvas_before"), origin, scope, submitted)
    material = target.get("material_version_ref")
    # Intent is never inferred from the appearance of a score in Canvas.
    if no_prior_intent:
        if packet.get("canvas_after") is not None:
            raise InvalidPacket("Preflight cannot consume a post-Return capture.")
        google = _object(packet.get("google_before"))
        google_at = _time(google.get("observed_at"))
        turned_in = _time(google.get("provider_turned_in_at"))
        if (
            _scope(google) != scope
            or google.get("placement_ref") != placement
            or not _ref(material)
            or google.get("material_version_ref") != material
            or _time(google.get("canvas_submitted_at")) != submitted
            or turned_in is None
            or google_at is None
            or google_at < max(submitted, turned_in, owner_at)
            or _points(google.get("points_possible")) != maximum
            or google.get("feedback_status") != "NONE"
            or "score" not in google
        ):
            return _result("HOLD_GOOGLE_TURN_IN")
        if (
            google.get("state") == "RETURNED"
            and _points(google["score"]) == score
            and _current(before, score, submitted, before_at)
        ):
            return _result(
                "ALREADY_CURRENT_NO_SEND",
                provider="OBSERVED_RETURNED",
                canvas="EXACT_POSTED",
            )
        if (
            google.get("state") != "TURNED_IN"
            or google["score"] is not None
            or any(
                before[k] is not None
                for k in ("score", "entered_score", "posted_at", "graded_at")
            )
        ):
            return _result("HOLD_NONBLANK_OR_CHANGED")
        return _result("PREVIEW_ONLY")

    started = _time(journal.get("intent_at"))
    if (
        _scope(journal) != scope
        or journal.get("canvas_origin") != origin
        or _time(journal.get("canvas_submitted_at")) != submitted
        or _points(journal.get("points_possible")) != maximum
        or not _ref(material)
        or journal.get("material_version_ref") != material
        or journal.get("placement_ref") != placement
        or not _ref(journal.get("intent_ref"))
        or not _ref(journal.get("approval_ref"))
        or journal.get("channel") != SCORE_ONLY
        or _points(journal.get("score")) != score
        or started is None
        or started < max(before_at, owner_at)
    ):
        raise InvalidPacket("Reconcile the original exact Return intent.")
    if any(
        before[k] is not None
        for k in ("score", "entered_score", "posted_at", "graded_at")
    ):
        return _result("HOLD_PRIOR_CANVAS_SCORE_NO_REPLAY")
    provider = "SEND_UNKNOWN_NO_REPLAY"
    accepted = None
    if phase == RETURNED:
        accepted = _time(journal.get("acknowledged_at"))
        if (
            accepted is None
            or accepted < started
            or not _ref(journal.get("acknowledgement_ref"))
        ):
            raise InvalidPacket(
                "Accepted Return requires its original acknowledgement."
            )
        provider = RETURNED

    if packet.get("canvas_after") is None:
        return _result(
            "RECONCILE_NO_REPLAY", provider=provider, canvas="READBACK_PENDING"
        )
    after, after_at = _canvas(packet["canvas_after"], origin, scope, submitted)
    if after_at < (accepted or started):
        raise InvalidPacket("Canvas readback predates the recorded action.")
    if any(before[k] != after[k] for k in GUARDED):
        return _result(
            "RECONCILE_NO_REPLAY",
            provider=provider,
            canvas="STATUS_OR_COMMENTS_CHANGED",
        )
    if _current(after, score, started, after_at):
        if provider == RETURNED:
            return _result("VERIFIED_POSTED", provider=provider, canvas="EXACT_POSTED")
        return _result("RECONCILE_NO_REPLAY", provider=provider, canvas="EXACT_POSTED")
    if all(
        after[k] is None for k in ("score", "entered_score", "posted_at", "graded_at")
    ):
        return _result(
            "RECONCILE_NO_REPLAY", provider=provider, canvas="READBACK_PENDING"
        )
    return _result(
        "RECONCILE_NO_REPLAY", provider=provider, canvas="SCORE_OR_POSTING_MISMATCH"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    args = parser.parse_args(argv)
    try:
        # Do not substitute a path check followed by open: the same descriptor
        # must enforce no-follow and verify owner-only permissions.
        nofollow = getattr(os, "O_NOFOLLOW", None)
        nonblock = getattr(os, "O_NONBLOCK", None)
        getuid = getattr(os, "getuid", None)
        if not nofollow or not nonblock or getuid is None:
            raise InvalidPacket("Owner-only packet opening is unavailable.")
        fd = os.open(args.packet, os.O_RDONLY | nofollow | nonblock)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_mode & 0o077
                or info.st_uid != getuid()
            ):
                raise InvalidPacket("Use an owner-only regular file.")
            content = stream.read(4 * 1024 * 1024 + 1)
        if len(content) > 4 * 1024 * 1024:
            raise InvalidPacket("Return evidence packet is too large.")
        result = evaluate(
            _object(
                json.loads(
                    content,
                    object_pairs_hook=_unique_fields,
                    parse_float=Decimal,
                    parse_constant=_reject_constant,
                )
            )
        )
    except (OSError, ValueError, InvalidOperation, RecursionError):
        result = _result("INVALID_INPUT_NO_ACTION")
        print(json.dumps(result, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(
        result["disposition"]
        not in {
            "PREVIEW_ONLY",
            "USE_STANDARD_SPEEDGRADER_REVIEW",
            "ALREADY_CURRENT_NO_SEND",
            "VERIFIED_POSTED",
        }
    )


if __name__ == "__main__":
    raise SystemExit(main())
