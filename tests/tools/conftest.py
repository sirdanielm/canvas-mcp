"""Isolate the new grade preflight in tests of unrelated grading behavior."""

from typing import Any
from unittest.mock import AsyncMock

import pytest


@pytest.fixture
def no_existing_grades(monkeypatch: pytest.MonkeyPatch) -> None:
    async def ungraded(endpoint: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {"user_id": int(uid), "assignment_id": int(params["assignment_ids[]"][0]),
             "assignment": {"id": int(params["assignment_ids[]"][0]), "course_id": int(endpoint.split("/")[2]),
                            "published": True, "group_category_id": None,
                            "anonymous_grading": False, "moderated_grading": False},
             "submission_comments": [], "score": None, "grade": None, "excused": False,
             "attempt": 1, "workflow_state": "submitted"}
            for uid in params["student_ids[]"]
        ]

    monkeypatch.setattr(
        "canvas_mcp.core.existing_grades.fetch_all_paginated_results", AsyncMock(side_effect=ungraded)
    )
