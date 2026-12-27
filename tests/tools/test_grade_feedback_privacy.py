"""Compare actual feedback privately, never its lossy display representation."""

import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import parse_qs

import httpx
import pytest
from fastmcp import Client, FastMCP

from canvas_mcp.core import client as canvas
from canvas_mcp.core.anonymization import scrub_free_text
from canvas_mcp.core.credentials import RequestCredentials
from canvas_mcp.tools import assignments, rubrics

BULK = "bulk_grade_submissions"
RUBRIC = "grade_with_rubric"
EXPECTED = "Private feedback marker alpha@example.invalid"
DIFFERENT = "Private feedback marker beta@example.invalid"
CRITERION = "Private criterion marker gamma@example.invalid"
ASSIGNMENT = "/api/v1/courses/1/assignments/2"
PREFLIGHT = "/api/v1/courses/1/students/submissions"
SUBMISSION = ASSIGNMENT + "/submissions/3"


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [BULK, RUBRIC])
@pytest.mark.parametrize("case", ["match", "mismatch", "duplicate", "plain"])
async def test_exact_feedback_under_anonymization(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str], tool: str, case: str,
) -> None:
    assert EXPECTED != DIFFERENT and scrub_free_text(EXPECTED) == scrub_free_text(DIFFERENT)
    comment = "Private feedback marker without contact" if case == "plain" else EXPECTED
    before = [{"comment": EXPECTED}] if case == "duplicate" else []
    after = [{"comment": DIFFERENT if case == "mismatch" else comment}]
    assignment = {
        "course_id": 1, "id": 2, "published": True, "group_category_id": None,
        "anonymous_grading": False, "moderated_grading": False, "points_possible": 10,
        "use_rubric_for_grading": tool == RUBRIC, "rubric": [{"id": "a"}],
    }
    row = {"assignment_id": 2, "user_id": 3, "attempt": 1, "excused": False}
    calls: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        if req.method == "GET" and req.url.path == ASSIGNMENT:
            return httpx.Response(200, json=assignment)
        if req.method == "GET" and req.url.path == PREFLIGHT:
            return httpx.Response(200, json=[{
                **row, "assignment": assignment, "workflow_state": "submitted",
                "score": None, "grade": None, "submission_comments": before,
            }])
        if req.url.path == SUBMISSION:
            # The sender's own PUT echo is insufficient. The GET may disagree.
            history = [{"comment": comment}] if req.method == "PUT" else after
            return httpx.Response(200, json={
                **row, "score": 5, "grade": "5", "submission_comments": history,
            })
        return httpx.Response(404)

    transport = httpx.MockTransport(handle)

    async def mocked_http(self: Any, request: httpx.Request) -> httpx.Response:
        return await transport.handle_async_request(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", mocked_http)
    config = SimpleNamespace(
        canvas_api_url="https://unused.invalid/api/v1", canvas_api_token="unused",
        max_concurrent_requests=2, api_timeout=2, enable_data_anonymization=True,
        log_api_requests=True, anonymization_debug=True,
    )
    credentials = RequestCredentials(api_token="fixture", api_url="https://canvas.example/api/v1")
    monkeypatch.setattr("canvas_mcp.core.config.get_config", lambda: config)
    monkeypatch.setattr(canvas, "get_request_credentials", lambda: credentials)
    monkeypatch.setattr(canvas, "is_http_request_active", lambda: True)
    caplog.set_level(logging.DEBUG, logger="canvas_mcp")
    mcp = FastMCP("feedback privacy fixture")
    arguments: dict[str, Any] = {"course_identifier": "1", "assignment_id": "2"}
    if tool == BULK:
        assignments.register_educator_assignment_tools(mcp)
        monkeypatch.setattr(assignments, "get_course_code", AsyncMock(return_value="TEST"))
        arguments["grades"] = {"3": {"grade": 5, "comment": comment}}
    else:
        rubrics.register_rubric_tools(mcp)
        monkeypatch.setattr(rubrics, "get_course_code", AsyncMock(return_value="TEST"))
        arguments.update(user_id="3", rubric_assessment={"a": {"points": 5, "comments": CRITERION}}, comment=comment)

    async with Client(mcp) as client:
        result = await client.call_tool_mcp(tool, arguments)
    text = result.content[0].text
    assert calls and all(req.url.host == "canvas.example" for req in calls)
    assert all(req.headers.get("Authorization") == "Bearer fixture" for req in calls)
    reads = [req for req in calls if req.method == "GET" and req.url.path == PREFLIGHT]
    assert len(reads) == 1 and "submission_comments" in reads[0].url.params.get_list("include[]")
    writes = [req for req in calls if req.method == "PUT"]
    success = "Graded:  1" if tool == BULK else "Submitted Successfully"
    if case == "duplicate":
        assert not writes and all(req.method == "GET" for req in calls)
        assert text.startswith("Error:") and success not in text
    else:
        assert len(writes) == 1 and writes[0].url.path == SUBMISSION
        sent = parse_qs(writes[0].content.decode())
        assert sent["comment[text_comment]"] == [comment]
        if tool == RUBRIC:
            assert sent["rubric_assessment[a][comments]"] == [CRITERION]
        assert calls[-1].method == "GET" and calls[-1].url.path == SUBMISSION
        assert "submission_comments" in calls[-1].url.params.get_list("include[]")
        if case == "mismatch":
            assert "UNKNOWN" in text and success not in text
        else:
            assert success in text and "UNKNOWN" not in text

    captured = capsys.readouterr()
    exposed = result.model_dump_json() + caplog.text + captured.out + captured.err
    for marker in ("Private feedback marker", "Private criterion marker", "@example.invalid"):
        assert marker not in exposed
