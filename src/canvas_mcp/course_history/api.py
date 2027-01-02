"""Teacher-only metadata projected from the configured Canvas account."""

from __future__ import annotations

import re
from typing import Any

from ..core.client import fetch_all_paginated_results, make_canvas_request
from ..core.write_outcome import RequestFailure, WriteOutcome
from ..mirror.core import ORIGIN, now, sha
from .journal import Hold, Run, require, save

Row = dict[str, Any]
STATES = ("available", "unpublished", "completed")
INCLUDE = ["term", "sections", "permissions"]


def numeric(value: object) -> str:
    require(re.fullmatch(r"[1-9][0-9]{0,18}", str(value)), "INVALID_ID")
    return str(value)


def checked(value: Any, kind: type = dict, *, sent: bool = False) -> Any:
    if isinstance(value, dict) and "error" in value:
        code = re.match(r"HTTP error: ([1-5][0-9]{2})\b", str(value["error"]))
        reason = "HTTP_" + code[1] if code else "REQUEST_FAILED"
        unknown = sent and (
            not isinstance(value, RequestFailure)
            or value.outcome == WriteOutcome.MAY_HAVE_WRITTEN
        )
        raise Hold(reason, uncertain=unknown)
    if type(value) is not kind:
        raise Hold("BAD_RESPONSE", uncertain=sent)
    return value


async def actor() -> str:
    profile = checked(await make_canvas_request("get", "/users/self/profile"))
    return sha((ORIGIN + "/" + numeric(profile.get("id"))).encode())


def teacher(row: Row) -> bool:
    return any(
        isinstance(e, dict)
        and e.get("type") in ("teacher", "TeacherEnrollment")
        and e.get("enrollment_state")
        not in ("deleted", "rejected", "invited", "inactive")
        for e in row.get("enrollments") or []
    )


def project(course: Row) -> Row:
    require(teacher(course), "TEACHING_COURSE_REQUIRED")
    return _projection(course)


def _projection(course: Row) -> Row:
    cid = numeric(course.get("id"))
    require(course.get("workflow_state") in STATES, "TEACHING_COURSE_REQUIRED")
    term = course.get("term") or {}
    require(isinstance(term, dict), "INVALID_TERM")
    sections = course.get("sections")
    require(sections is None or isinstance(sections, list), "INVALID_SECTIONS")
    details = None
    if isinstance(sections, list):
        require(
            all(isinstance(s, dict) and "id" in s for s in sections),
            "INVALID_SECTIONS",
        )
        details = sorted(
            [{"id": int(numeric(s["id"])), "name": s.get("name")} for s in sections],
            key=lambda r: r["id"],
        )
        require(len({s["id"] for s in details}) == len(details), "DUPLICATE_SECTION")
    actual_name = course.get("original_name") or course.get("name")
    return {
        "id": cid,
        "name": actual_name,
        "code": course.get("course_code"),
        "term": term.get("name"),
        "term_id": course.get("enrollment_term_id"),
        "term_start": term.get("start_at"),
        "term_end": term.get("end_at"),
        "state": course["workflow_state"],
        "created": course.get("created_at"),
        "start": course.get("start_at"),
        "end": course.get("end_at"),
        "public": course.get("is_public"),
        "blueprint": course.get("blueprint"),
        "account": course.get("account_id"),
        "sections": details,
        "sis_binding": sha(str(course["sis_course_id"]).encode())
        if course.get("sis_course_id")
        else None,
    }


async def inventory(*, held: dict[str, str] | None = None) -> dict[str, Row]:
    """Keep identifiable bad projections out of every candidate set."""
    rows = checked(
        await fetch_all_paginated_results(
            "/courses",
            {
                "enrollment_type": "teacher",
                "state[]": list(STATES),
                "include[]": INCLUDE,
            },
        ),
        list,
    )
    result = {}
    seen: set[str] = set()
    for row in rows:
        require(isinstance(row, dict), "INVALID_COURSE")
        if not teacher(row):
            continue
        cid = numeric(row.get("id"))
        require(cid not in seen, "DUPLICATE_COURSE")
        seen.add(cid)
        try:
            result[cid] = project(row)
        except Hold as exc:
            if held is not None:
                held[cid] = exc.code
    require(seen, "TEACHING_COURSES_NOT_FOUND")
    return result


async def details(cid: str) -> Row:
    path = "/courses/" + numeric(cid)
    row = checked(await make_canvas_request("get", path, params={"include[]": INCLUDE}))
    require(numeric(row.get("id")) == cid, "COURSE_MISMATCH")
    if row.get("sections") is None:
        row["sections"] = checked(
            await fetch_all_paginated_results(path + "/sections"), list
        )
    # The single-course endpoint may omit the caller's concluded enrollments.
    # Require a current, independent teacher-list match in that case.
    if not teacher(row):
        current = (await inventory()).get(cid)
        if current is None or current["state"] != "completed":
            raise Hold("TEACHING_COURSE_REQUIRED")
        observed = _projection(row)
        require(observed == current, "COURSE_MISMATCH")
        return observed
    return project(row)


async def personal_details(cid: str) -> Row:
    """Some co-taught courses repeat an embedded section for each instructor.

    Only reconcile a personal display label. Require three independent views
    to agree on the exact ID/name pairs, including the dedicated sections list.
    Official edits and exports still require an unambiguous course response.
    """
    try:
        return await details(cid)
    except Hold as exc:
        if exc.code != "DUPLICATE_SECTION":
            raise
    path = "/courses/" + numeric(cid)
    row = checked(await make_canvas_request("get", path, params={"include[]": INCLUDE}))
    require(numeric(row.get("id")) == cid, "COURSE_MISMATCH")
    actual = checked(await fetch_all_paginated_results(path + "/sections"), list)
    require(
        actual and all(numeric(s.get("course_id")) == cid for s in actual),
        "SECTION_COURSE_MISMATCH",
    )

    def pairs(rows: list[Row]) -> set[tuple[str, str]]:
        return {(numeric(s["id"]), s["name"]) for s in rows}

    require(pairs(row.get("sections") or []) == pairs(actual), "SECTION_CONFLICT")
    canonical = project({**row, "sections": actual})
    require((await inventory()).get(cid) == canonical, "COURSE_CHANGED")
    return canonical


async def permissions(cid: str) -> dict[str, bool]:
    keys = [
        "update_course_details",
        "manage_course_details",
        "manage_course_content_edit",
        "read",
        "read_as_admin",
        "export_content",
    ]
    raw = checked(
        await make_canvas_request(
            "get",
            "/courses/" + numeric(cid) + "/permissions",
            params={"permissions[]": keys},
        )
    )
    return {k: raw[k] for k in keys if type(raw.get(k)) is bool}


async def inspect_sections(run: Run, source: Row, ids: list[str]) -> Row:
    """Compare a teacher's earlier inventory with a fresh paginated section list."""
    from ..core.course_sections import snapshot

    require(
        len(ids) == len(set(ids)) and set(ids) <= source["courses"].keys(),
        "OUT_OF_SCOPE",
    )
    counts = {"verified": 0, "held": 0, "sections": 0}
    for cid in ids:
        try:
            with run.stage("section_audit", cid) as event:
                try:
                    live = await snapshot(numeric(cid))
                except ValueError as exc:
                    raise Hold(str(exc)) from exc
                projected = [
                    {"id": s["id"], "name": s["name"]} for s in live["sections"]
                ]
                equal = projected == source["courses"][cid]["sections"]
                save(
                    run.root / "sections" / run.sequence / (cid + ".json"),
                    {**live, "inventory_match": equal, "at": now()},
                )
                require(equal and not live["repeated_ids"], "SECTION_REVIEW")
                counts["sections"] += len(projected)
                counts["verified"] += 1
                event.finish(
                    "COMPLETE",
                    "VERIFIED",
                    {
                        "sections": len(projected),
                        "repeated_names": len(live["repeated_names"]),
                    },
                )
        except Hold:
            counts["held"] += 1
    return counts
