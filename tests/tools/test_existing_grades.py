"""General grading tools may only proceed on a complete, ungraded first attempt."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs

import httpx
import pytest
from fastmcp import Client, FastMCP

from canvas_mcp.core import client as canvas
from canvas_mcp.tools import assignments, rubrics

BASE = "https://canvas.example/api/v1"
READ = "/api/v1/courses/1/students/submissions"
ASSIGNMENT = "/api/v1/courses/1/assignments/2"
BULK = "bulk_grade_submissions"
RUBRIC = "grade_with_rubric"
INDIVIDUAL = {
    "id": 2, "course_id": 1, "published": True, "group_category_id": None,
    "moderated_grading": False, "anonymous_grading": False, "points_possible": 10,
}


@pytest.mark.parametrize("invalid", ["", "0", "000", "bad", " 1"])
def test_invalid_expected_ids_cannot_match_invalid_response(invalid: str) -> None:
    from canvas_mcp.core.existing_grades import supported_assignment

    assert not supported_assignment({**INDIVIDUAL, "course_id": invalid}, invalid, "2")
    assert not supported_assignment({**INDIVIDUAL, "id": invalid}, 1, invalid)


def ungraded(uid: int = 3, **fields: Any) -> dict[str, Any]:
    return {
        "assignment_id": 2, "user_id": uid, "score": None, "grade": None,
        "assignment": dict(INDIVIDUAL), "submission_comments": [],
        "excused": False, "workflow_state": "submitted", "attempt": 1, **fields,
    }


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Exercise the actual pagination, form encoding and MCP boundary in isolation."""
    config = SimpleNamespace(
        canvas_api_url=BASE, canvas_api_token="fixture", max_concurrent_requests=2,
        api_timeout=1, log_api_requests=False, enable_data_anonymization=False,
        anonymization_debug=False,
    )
    monkeypatch.setattr("canvas_mcp.core.config.get_config", lambda: config)
    monkeypatch.setattr(canvas, "get_request_credentials", lambda: None)
    monkeypatch.setattr(canvas, "is_http_request_active", lambda: False)
    for module in (assignments, rubrics):
        monkeypatch.setattr(module, "get_course_id", AsyncMock(return_value="1"))
        monkeypatch.setattr(module, "get_course_code", AsyncMock(return_value="TEST"))
    return []


async def run(
    requests: list[httpx.Request], tool: str, pages: list[Any], *, write_status: int = 200,
    after: Any = None, points_possible: Any = 10, **arguments: Any,
) -> str:
    def handle(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        if req.method == "GET" and req.url.path == ASSIGNMENT:
            return httpx.Response(200, json={**INDIVIDUAL, "points_possible": points_possible,
                                             "use_rubric_for_grading": True, "rubric": [{"id": "a"}]})
        if req.method == "GET" and req.url.path == READ:
            page = int(req.url.params.get("page", "1"))
            rows = pages[page - 1]
            if callable(rows):
                rows = rows(req.url.params.get_list("student_ids[]"))
            if rows is None:
                return httpx.Response(403, json={"error": "fixture"})
            headers = {}
            if page < len(pages):
                headers["Link"] = f'<{req.url.copy_set_param("page", page + 1)}>; rel="next"'
            return httpx.Response(200, json=rows, headers=headers)
        if req.method == "GET" and req.url.path.startswith(ASSIGNMENT + "/submissions/"):
            uid = int(req.url.path.split("/")[-1])
            return httpx.Response(200, json=ungraded(uid, score=5, grade="5") if after is None else after)
        if req.method == "PUT":
            return httpx.Response(write_status, json={"grade": "5", "score": 5})
        return httpx.Response(404)

    mcp = FastMCP("grade fixture")
    if tool == BULK:
        assignments.register_educator_assignment_tools(mcp)
        arguments.setdefault("grades", {"3": {"grade": 5}})
    else:
        rubrics.register_rubric_tools(mcp)
        arguments.update(user_id="3")
        arguments.setdefault("rubric_assessment", {"a": {"points": 5}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with patch.object(canvas, "_get_http_client", return_value=http):
            async with Client(mcp) as client:
                result = await client.call_tool(tool, {
                    "course_identifier": "1", "assignment_id": "2", **arguments,
                })
    return result.content[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [RUBRIC, BULK])
@pytest.mark.parametrize("fields", [
    {"score": 9, "grader_id": 6},
    {"score": 0, "late": True, "grader_id": None, "graded_at": "2026-01-01T12:00:00Z",
     "submitted_at": "2026-01-02T12:00:00Z"},
    {"score": 4, "grader_id": -2, "grade_matches_current_submission": False},
    {"grade": "complete"}, {"excused": True}, {"excused": "false"},
    {"entered_score": 0}, {"entered_grade": "incomplete"}, {"attempt": 2}, {"attempt": True}, {"attempt": None}, {"workflow_state": "graded"},
    {"grade_matches_current_submission": False}, {"graded_at": "2026-01-01T12:00:00Z"},
])
async def test_held_attempt_never_writes(
    requests: list[httpx.Request], tool: str, fields: dict[str, Any],
) -> None:
    text = await run(requests, tool, [[ungraded(**fields)]])
    assert requests and all(r.method == "GET" for r in requests)
    assert text.startswith("Error:") and "review" in text.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [RUBRIC, BULK])
@pytest.mark.parametrize("pages", [
    [[]], [None], [[ungraded()], None], [[ungraded()], [ungraded()]],
    [[ungraded(), ungraded(4)]], [[ungraded(5)]], [[ungraded(assignment_id=9)]],
    [[ungraded(course_id=5)]], [[ungraded(), "not a submission"]], [[ungraded(error="incomplete")]],
    *[
        [[{k: v for k, v in ungraded().items() if k != field}]]
        for field in ("grade", "score", "attempt", "excused", "assignment_id", "user_id")
    ],
])
async def test_incomplete_or_ambiguous_read_never_writes(
    requests: list[httpx.Request], tool: str, pages: list[Any],
) -> None:
    text = await run(requests, tool, pages)
    assert len([r for r in requests if r.url.path == READ]) == len(pages)
    assert all(r.method == "GET" for r in requests)
    assert "review" in text.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
async def test_preflight_covers_every_user_before_any_send(
    requests: list[httpx.Request], dry_run: bool,
) -> None:
    rows = [[ungraded()], [ungraded(4, score=0)]]
    text = await run(
        requests, BULK, rows, grades={"3": {"grade": 6}, "0004": {"grade": 5}},
        max_concurrent=1, rate_limit_delay=0, dry_run=dry_run,
    )
    assert [r.method for r in requests] == ["GET", "GET"]
    assert requests[0].url.path == READ
    assert requests[0].url.params.get_list("student_ids[]") == ["3", "0004"]
    assert requests[0].url.params.get_list("assignment_ids[]") == ["2"]
    assert "No grades were submitted" in text


@pytest.mark.asyncio
async def test_duplicate_input_aliases_cannot_dispatch_twice(requests: list[httpx.Request]) -> None:
    text = await run(requests, BULK, [[ungraded()]], grades={"3": {"grade": 1}, "03": {"grade": 3}})
    assert not requests
    assert "duplicate" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [RUBRIC, BULK])
async def test_ungraded_attempt_uses_existing_form_contract(
    requests: list[httpx.Request], tool: str,
) -> None:
    text = await run(requests, tool, [[ungraded()]])
    writes = [req for req in requests if req.method != "GET"]
    assert len(writes) == 1
    assert writes[0].method == "PUT" and writes[0].url.path == ASSIGNMENT + "/submissions/3"
    assert requests.index(writes[0]) > 0
    assert requests[requests.index(writes[0]) - 1].url.path == READ
    form = parse_qs(writes[0].content.decode())
    if tool == BULK:
        assert form == {"submission[posted_grade]": ["5"]}
        assert "Graded:  1" in text
    else:
        assert form == {"rubric_assessment[a][points]": ["5"]}
        assert "Submitted Successfully" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [RUBRIC, BULK])
async def test_rate_limited_write_is_not_replayed(
    requests: list[httpx.Request], tool: str,
) -> None:
    text = await run(requests, tool, [[ungraded()]], write_status=429)
    assert len([req for req in requests if req.method == "PUT"]) == 1
    assert "Graded:  1" not in text and "Submitted Successfully" not in text


@pytest.mark.asyncio
async def test_large_run_preflights_in_groups_before_dispatch(requests: list[httpx.Request]) -> None:
    grades = {str(i): {"grade": 5} for i in range(1, 121)}

    def rows(users: list[str]) -> list[dict[str, Any]]:
        return [ungraded(int(uid), score=0 if uid == "120" else None) for uid in users]

    text = await run(requests, BULK, [rows], grades=grades, rate_limit_delay=0)
    assert [req.method for req in requests] == ["GET", "GET"]
    groups = [req.url.params.get_list("student_ids[]") for req in requests]
    assert groups == [list(grades)[:100], list(grades)[100:]]
    assert "No grades were submitted" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
async def test_holds_follow_input_positions_across_chunks_without_private_fields(
    requests: list[httpx.Request], dry_run: bool,
) -> None:
    feedback = "Private fixture for learner@example.invalid"
    grades = {f"00{i}": {"grade": 61, "comment": feedback} for i in range(51001, 51104)}

    def rows(users: list[str]) -> list[dict[str, Any]]:
        result = []
        for ident in reversed(users):
            uid = int(ident)
            row = ungraded(uid)
            if uid in (51001, 51099, 51102):
                row.update(score=87, grader_id=71234)
            if uid in (51003, 51101):
                row["submission_comments"] = [{"comment": feedback}]
            if uid == 51103:
                row["assignment"] = {**INDIVIDUAL, "group_category_id": 70003}
            result.append(row)
        return result

    text = await run(requests, BULK, [rows], grades=grades, dry_run=dry_run)
    assert [req.method for req in requests] == ["GET", "GET"]
    assert text.startswith("Error:") and text.endswith("No grades were submitted.")
    assert "Held request positions 1, 99, 102." in text
    assert "Held request positions 3, 101." in text
    assert "Held request position 103." in text
    assert "first attempt" in text and "feedback" in text and "grading settings" in text
    assert all(str(uid) not in text for uid in range(51001, 51104))
    assert all(token not in text for token in ("61", "87", "71234", "70003", "Private", "@"))


@pytest.mark.asyncio
@pytest.mark.parametrize("last", [
    None, [], [ungraded(80001)], [ungraded(80101), ungraded(80101)],
    [ungraded(80101, assignment={**INDIVIDUAL, "course_id": 9})],
    [ungraded(80101, assignment=None)], [ungraded(80101, error="truncated")],
])
async def test_ambiguous_later_chunk_does_not_claim_complete_positions(
    requests: list[httpx.Request], last: Any,
) -> None:
    def rows(users: list[str]) -> Any:
        if len(users) == 1:
            return last
        return [ungraded(int(uid), excused=True) for uid in users]

    grades = {str(i): {"grade": 1} for i in range(80001, 80102)}
    text = await run(requests, BULK, [rows], grades=grades)
    assert [req.method for req in requests] == ["GET", "GET"]
    assert text.startswith("Error: Review") and "No grades were submitted" in text
    assert "Held request" not in text and "80001" not in text and "80101" not in text


@pytest.mark.asyncio
async def test_later_batch_rechecks_before_dispatch(requests: list[httpx.Request]) -> None:
    def rows(users: list[str]) -> list[dict[str, Any]]:
        if users == ["3", "4"]:
            return [ungraded(), ungraded(4)]
        return [ungraded(4, score=9)]

    text = await run(
        requests, BULK, [rows], grades={"3": {"grade": 5}, "4": {"grade": 5}},
        max_concurrent=1, rate_limit_delay=0,
    )
    assert [r.method for r in requests] == ["GET", "PUT", "GET", "GET"]
    assert requests[1].url.path == ASSIGNMENT + "/submissions/3"
    assert requests[2].url.path == ASSIGNMENT + "/submissions/3"
    assert requests[3].url.params.get_list("student_ids[]") == ["4"]
    assert "Stopped before batch 2" in text and "Reconcile" in text
    assert "Held request position 2." in text and "1 earlier" in text
    assert "User " not in text and "Course:" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    {}, {"grade": None}, {"grade": ""}, {"grade": " NaN "}, {"grade": False},
    {"grade": "EX"}, {"grade": ["5"]}, {"grade": 1, "rubric_assessment": {"a": {"points": 1}}},
    {"rubric_assessment": None}, {"rubric_assessment": {}},
    {"rubric_assessment": {"a": {}}}, {"rubric_assessment": {"b": {"points": 3}}},
    {"rubric_assessment": {"a": {"points": True}}},
])
async def test_bad_later_payload_stops_all_writes(requests: list[httpx.Request], bad: dict[str, Any]) -> None:
    text = await run(requests, BULK, [[ungraded(), ungraded(4)]],
                     grades={"3": {"grade": 5}, "4": bad}, max_concurrent=1)
    assert text.startswith("Error:")
    assert all(req.method == "GET" for req in requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("assessment", [{}, {"a": {}}, {"a": {"points": None}}, {"b": {"points": 5}}])
async def test_bad_rubric_cannot_append_comment(requests: list[httpx.Request], assessment: dict[str, Any]) -> None:
    text = await run(requests, RUBRIC, [[ungraded()]], rubric_assessment=assessment, comment="fixture")
    assert text.startswith("Error:")
    assert all(req.method == "GET" for req in requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [BULK, RUBRIC])
@pytest.mark.parametrize("fields", [
    {"assignment": None}, {"assignment": {**INDIVIDUAL, "course_id": 9}},
    {"assignment": {**INDIVIDUAL, "group_category_id": 7}},
    {"assignment": {**INDIVIDUAL, "moderated_grading": True}},
    {"assignment": {**INDIVIDUAL, "anonymous_grading": True}},
    {"assignment": {**INDIVIDUAL, "published": False}},
    {"assignment_visible": False}, {"in_closed_grading_period": True},
    {"rubric_assessment": {"a": {"points": 0}}}, {"redo_request": True},
])
async def test_unsupported_submissions_held(requests: list[httpx.Request], tool: str, fields: dict[str, Any]) -> None:
    text = await run(requests, tool, [[ungraded(**fields)]])
    assert text.startswith("Error:")
    assert all(req.method == "GET" for req in requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [BULK, RUBRIC])
@pytest.mark.parametrize("history", [None, [{}], [{"comment": "fixture"}]])
async def test_unknown_or_duplicate_comment_held(requests: list[httpx.Request], tool: str, history: Any) -> None:
    args = {"comment": "fixture"} if tool == RUBRIC else {"grades": {"3": {"grade": 5, "comment": "fixture"}}}
    text = await run(requests, tool, [[ungraded(submission_comments=history)]], **args)
    assert text.startswith("Error:")
    assert all(req.method == "GET" for req in requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [BULK, RUBRIC])
@pytest.mark.parametrize("after", [
    {}, ungraded(), ungraded(4, score=5, grade="5"), ungraded(score=5, grade="5", attempt=2),
    ungraded(score=5, grade="5", assignment_id=9), ungraded(score=4, grade="4"),
])
async def test_failed_get_does_not_claim_success_or_replay(
    requests: list[httpx.Request], tool: str, after: Any,
) -> None:
    text = await run(requests, tool, [[ungraded()]], after=after)
    assert "UNKNOWN" in text and "Do not replay" in text
    assert [req.method for req in requests][-2:] == ["PUT", "GET"]
    assert sum(req.method == "PUT" for req in requests) == 1


@pytest.mark.asyncio
async def test_multigroup_rechecks_first_bounded_batch(requests: list[httpx.Request]) -> None:
    grades = {str(i): {"grade": 5} for i in range(1, 102)}

    def rows(users: list[str]) -> list[dict[str, Any]]:
        return [ungraded(int(uid), score=7 if len(requests) == 3 else None) for uid in users]

    text = await run(requests, BULK, [rows], grades=grades, max_concurrent=1000, rate_limit_delay=0)
    assert "Stopped before batch 1" in text
    assert [req.method for req in requests] == ["GET", "GET", "GET"]
    assert requests[-1].url.params.get_list("student_ids[]") == list(grades)[:5]


@pytest.mark.asyncio
async def test_uncertain_first_write_stops_later_batches(requests: list[httpx.Request]) -> None:
    text = await run(requests, BULK, [[ungraded(), ungraded(4)]], grades={"3": {"grade": 5}, "4": {"grade": 5}},
                     max_concurrent=1, rate_limit_delay=0, write_status=500)
    assert "UNKNOWN" in text and "Do not replay" in text
    assert [req.method for req in requests] == ["GET", "PUT"]


@pytest.mark.asyncio
@pytest.mark.parametrize("requested", [8, "8", "8%", "B"])
async def test_matching_put_and_get_must_also_match_requested_grade(
    requests: list[httpx.Request], requested: Any,
) -> None:
    # Both PUT and GET report five points, which is not the requested grade.
    text = await run(requests, BULK, [[ungraded()]], grades={"3": {"grade": requested}})
    assert "UNKNOWN" in text and "Graded:  1" not in text
    if requested == "8%":
        assert [req.method for req in requests] == ["GET", "GET", "PUT", "GET"]
        assert requests[0].url.path == ASSIGNMENT
    else:
        assert [req.method for req in requests] == ["GET", "PUT", "GET"]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [BULK, RUBRIC])
@pytest.mark.parametrize("absent", ["group_category_id", "published", "moderated_grading", "anonymous_grading"])
async def test_incomplete_assignment_settings_stop_before_write(
    requests: list[httpx.Request], tool: str, absent: str,
) -> None:
    assignment = {k: v for k, v in INDIVIDUAL.items() if k != absent}
    text = await run(requests, tool, [[ungraded(assignment=assignment)]])
    assert any(req.url.path == READ for req in requests)
    assert all(req.method == "GET" for req in requests)
    assert text.startswith("Error:")


@pytest.mark.asyncio
async def test_percentage_is_confirmed_by_points_and_independent_read(requests: list[httpx.Request]) -> None:
    text = await run(requests, BULK, [[ungraded()]], grades={"3": {"grade": "50%"}})
    assert "Graded:  1" in text and "UNKNOWN" not in text
    assert [r.method for r in requests] == ["GET", "GET", "PUT", "GET"]
    assert requests[0].url.path == ASSIGNMENT
    assert requests[-1].url.path == ASSIGNMENT + "/submissions/3"
    assert parse_qs(requests[2].content.decode()) == {"submission[posted_grade]": ["50%"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("denominator", [None, False, 0, -1, "10", 20])
async def test_unverified_or_changed_points_hold_percentages(
    requests: list[httpx.Request], denominator: Any,
) -> None:
    text = await run(requests, BULK, [[ungraded()]], grades={"3": {"grade": "50%"}},
                     points_possible=denominator)
    assert text.startswith("Error:")
    assert requests and all(req.method == "GET" for req in requests)
