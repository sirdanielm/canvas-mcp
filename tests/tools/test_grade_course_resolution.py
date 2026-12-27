"""Grading resolves the caller's course once and uses its numeric ID throughout."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastmcp import Client, FastMCP

from canvas_mcp.core import cache, existing_grades
from canvas_mcp.tools import assignments, rubrics

BULK = "bulk_grade_submissions"
RUBRIC = "grade_with_rubric"
READ = "/courses/17/students/submissions"
ASSIGNMENT = "/courses/17/assignments/2"
SUBMISSION = ASSIGNMENT + "/submissions/3"


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [BULK, RUBRIC])
@pytest.mark.parametrize(("identifier", "eligible"), [
    ("sis_course_id:LOCAL", True), ("sis_course_id:REMOTE", True),
    ("Chem 101", True), ("general chemistry", True),
    ("Ambiguous", False), ("No such course", False), ("000", False),
    ("sis_course_id:INVALID", False), ("sis_course_id:bad/path", False),
])
async def test_exact_numeric_course_or_no_grading_request(
    monkeypatch: pytest.MonkeyPatch, tool: str, identifier: str, eligible: bool,
) -> None:
    # An HTTP request must resolve against the caller's courses, even if the
    # shared stdio cache maps that name to another course.
    monkeypatch.setattr(cache, "is_http_request_active", lambda: True)
    monkeypatch.setattr(cache, "course_records_cache", [("99", "Chem 101", "General Chemistry", "LOCAL")])
    courses = [
        {"id": 17, "course_code": "Chem 101", "name": "General Chemistry", "sis_course_id": "LOCAL"},
        {"id": 18, "name": "Ambiguous"}, {"id": 19, "course_code": "Ambiguous"},
    ]
    monkeypatch.setattr(cache, "fetch_all_paginated_results", AsyncMock(return_value=courses))
    lookup = AsyncMock(return_value={"id": 17 if identifier == "sis_course_id:REMOTE" else "invalid"})
    monkeypatch.setattr(cache, "make_canvas_request", lookup)
    calls: list[tuple[str, str]] = []
    settings = {
        "course_id": 17, "id": 2, "published": True, "group_category_id": None,
        "moderated_grading": False, "anonymous_grading": False, "grading_type": "points",
        "use_rubric_for_grading": tool == RUBRIC, "rubric": [{"id": "a"}],
    }
    row = {"course_id": 17, "assignment_id": 2, "user_id": 3, "attempt": 1, "excused": False}

    async def preflight(path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        calls.append(("get", path))
        return [{**row, "assignment": settings, "score": None, "grade": None, "workflow_state": "submitted"}]

    async def request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        calls.append((method, path))
        if path == ASSIGNMENT:
            return settings
        return {**row, "score": 5, "grade": "5"}

    monkeypatch.setattr(existing_grades, "fetch_all_paginated_results", preflight)
    mcp = FastMCP("course resolution")
    module = assignments if tool == BULK else rubrics
    monkeypatch.setattr(module, "make_canvas_request", request)
    monkeypatch.setattr(module, "get_course_code", AsyncMock(return_value="Chem 101"))
    args: dict[str, Any] = {"course_identifier": identifier, "assignment_id": 2}
    if tool == BULK:
        assignments.register_educator_assignment_tools(mcp)
        args["grades"] = {"3": {"grade": 5}}
    else:
        rubrics.register_rubric_tools(mcp)
        args.update(user_id=3, rubric_assessment={"a": {"points": 5}})
    async with Client(mcp) as client:
        result = await client.call_tool(tool, args)
    text = result.content[0].text
    if identifier in {"sis_course_id:REMOTE", "sis_course_id:INVALID"}:
        lookup.assert_awaited_once_with("get", f"/courses/{identifier}")
    else:
        lookup.assert_not_awaited()
    if eligible:
        assert ("Graded:  1" if tool == BULK else "Submitted Successfully") in text
        expected = [("get", ASSIGNMENT)] if tool == RUBRIC else []
        assert calls == [*expected, ("get", READ), ("put", SUBMISSION), ("get", SUBMISSION)]
    else:
        assert text.startswith("Error:")
        assert not calls
