"""Strict teacher inventory through the repository's paginated Canvas clients."""

from __future__ import annotations

import re
from typing import Literal

from ..core.cache import resolve_numeric_course_id
from ..core.client import fetch_all_paginated_results, make_canvas_request
from ..course_history.api import actor, checked, numeric, teacher
from ..course_history.journal import Hold, require
from ..mirror.core import encoded, sha
from .profile import Profile, Row

Root = Literal["rest", "quiz"]


async def get(path: str, params: Row | None = None, *, api_root: Root = "rest") -> Row:
    return dict(
        checked(
            await make_canvas_request("get", path, params=params, api_root=api_root)
        )
    )


async def many(
    path: str, params: Row | None = None, *, api_root: Root = "rest"
) -> list[Row]:
    raw = await fetch_all_paginated_results(path, params, api_root=api_root)
    if isinstance(raw, dict) and "error" in raw:
        message = str(raw["error"])
        if message.startswith("Invalid paginated response"):
            raise Hold("LIST_SHAPE")
        if "pagination" in message.lower():
            raise Hold("PAGINATION_FAILED")
    values = checked(raw, list)
    require(all(type(row) is dict for row in values), "MALFORMED_LIST")
    return list(values)


async def check_binding(profile: Profile) -> None:
    cid, err = await resolve_numeric_course_id(profile.course)
    require(not err and str(cid) == profile.course, "COURSE_MISMATCH")
    require(await actor() == profile.actor, "ACCOUNT_MISMATCH")
    row = await get(f"/courses/{cid}")
    require(teacher(row), "TEACHING_COURSE_REQUIRED")
    require(
        numeric(row.get("id")) == profile.course
        and row.get("course_code") == profile.code
        and numeric(row.get("enrollment_term_id")) == profile.term,
        "COURSE_MISMATCH",
    )
    require(
        row.get("workflow_state") == "unpublished"
        and row.get("is_public") is False
        and not row.get("blueprint"),
        "CLOSED_DRAFT_COURSE_REQUIRED",
    )


def unique(rows: list[Row]) -> list[Row]:
    require(
        len({numeric(r.get("id")) for r in rows}) == len(rows), "DUPLICATE_INVENTORY"
    )
    return rows


def related(title: str, unit: int) -> bool:
    # Include old and differently cased course titles to prevent parallel drafts.
    return bool(
        re.search(
            rf"\b(?:unit|u)\s*0*{unit}(?=\b|q\b|quiz\b|[-_.])",
            title.replace("_", " "),
            re.I,
        )
    )


def matches(row: Row, unit: int) -> bool:
    return related(str(row.get("title") or row.get("name") or ""), unit)


def projection(row: Row) -> Row:
    return {
        k: row[k]
        for k in (
            "id",
            "published",
            "workflow_state",
            "points_possible",
            "assessment_question_count",
            "question_count",
            "assignment_id",
        )
        if k in row
    }


async def inventory(p: Profile, unit: int) -> Row:
    await check_binding(p)
    base = "/courses/" + p.course
    results: Row = {}
    errors: dict[str, str] = {}
    endpoints: list[tuple[str, str, Row | None, Root]] = [
        (
            "banks",
            "/question_banks",
            {
                "context_type": "Course",
                "context_id": p.course,
                "include_question_count": "true",
            },
            "rest",
        ),
        ("classic", base + "/quizzes", None, "rest"),
        ("new", base + "/quizzes", None, "quiz"),
        ("assignments", base + "/assignments", None, "rest"),
        ("migrations", base + "/content_migrations", None, "rest"),
        ("systems", base + "/content_migrations/migrators", None, "rest"),
        ("modules", base + "/modules", None, "rest"),
    ]
    for name, path, params, root in endpoints:
        try:
            data = await many(path, params, api_root=root)
            if name != "systems":
                unique(data)
            if name == "banks":
                require(
                    all(
                        numeric(x.get("context_id")) == p.course
                        and x.get("context_type") == "Course"
                        for x in data
                    ),
                    "BANK_SCOPE_MISMATCH",
                )
            if name == "assignments":
                require(
                    all(numeric(x.get("course_id")) == p.course for x in data),
                    "ASSIGNMENT_SCOPE_MISMATCH",
                )
            results[name] = data
        except Hold as exc:
            errors[name] = exc.code
    try:
        results["permissions"] = await get(
            base + "/permissions",
            {
                "permissions[]": [
                    "read_question_banks",
                    "manage_assignments_add",
                    "manage_course_content_add",
                    "manage_course_content_edit",
                ]
            },
        )
    except Hold as exc:
        errors["permissions"] = exc.code
    try:
        features = checked(
            await fetch_all_paginated_results(base + "/features/enabled"), list
        )
        require(all(type(v) is str for v in features), "FEATURE_LIST_INVALID")
        results["features"] = sorted(x for x in features if "quiz" in x or "bank" in x)
    except Hold as exc:
        errors["features"] = exc.code
    return {"resources": results, "errors": errors}


def summary(snapshot: Row, unit: int) -> Row:
    r = snapshot["resources"]
    found = {}
    for key in ("classic", "banks", "new", "assignments"):
        if key not in r:
            continue
        found[key] = [
            projection(x)
            for x in r[key]
            if matches(x, unit)
            and (
                key != "assignments"
                or x.get("is_quiz_lti_assignment")
                or "online_quiz" in (x.get("submission_types") or [])
                or re.search(r"\bquiz\b", str(x.get("name")), re.I)
            )
        ]
    return {
        "errors": snapshot["errors"],
        "counts": {k: len(v) for k, v in r.items()},
        "matching": found,
        "quiz_features": r.get("features"),
        "importers": [
            x["type"]
            for x in r.get("systems", [])
            if x.get("type")
            in (
                "qti_converter",
                "common_cartridge_importer",
                "canvas_cartridge_importer",
            )
        ],
        "permissions": {
            k: v for k, v in r.get("permissions", {}).items() if type(v) is bool
        },
        "migrations": [
            projection(x)
            for x in r.get("migrations", [])
            if x.get("workflow_state")
            not in ("completed", "failed", "imported", "completed_with_issues")
        ],
        "modules_published": sum(
            x.get("published") is not False for x in r.get("modules", [])
        ),
    }


def fingerprint(p: Profile, unit: int, snapshot: Row) -> str:
    # Counts alone cannot catch simultaneous deletion and creation.
    core = {
        k: sorted(
            (
                str(x["id"]),
                x.get("title") or x.get("name"),
                x.get("published"),
                x.get("workflow_state"),
                x.get("assessment_question_count"),
            )
            for x in v
        )
        for k, v in snapshot["resources"].items()
        if k not in ("permissions", "systems", "features")
    }
    return sha(encoded([p.scope_digest(), unit, summary(snapshot, unit), core]))
