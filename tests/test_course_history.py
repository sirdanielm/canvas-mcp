"""Offline contracts for the local, explicitly scoped course operator."""

from unittest.mock import AsyncMock, patch

import pytest

from canvas_mcp.course_history import api
from canvas_mcp.course_history.journal import Hold, Run, load


def course(**extra):
    return {
        "id": 15,
        "name": "Course nick",
        "original_name": "Science",
        "course_code": "SciA1",
        "workflow_state": "available",
        "term": {"id": 10, "name": "School 22/23 S2"},
        "enrollment_term_id": 10,
        "enrollments": [{"type": "teacher", "role": "TeacherEnrollment"}],
        "sections": [{"id": 63, "name": "A1", "students": ["PRIVATE"]}],
        **extra,
    }


async def test_inventory_only_projects_teacher_course_identity(tmp_path):
    other = course(
        id=18, enrollments=[{"type": "student", "role": "StudentEnrollment"}]
    )
    request = AsyncMock(return_value=[course(), other])
    with patch.object(api, "fetch_all_paginated_results", request):
        rows = await api.inventory()
    assert list(rows) == ["15"]
    assert rows["15"]["name"] == "Science"
    assert rows["15"]["term"] == "School 22/23 S2"
    assert rows["15"]["sections"] == [{"id": 63, "name": "A1"}]
    assert "PRIVATE" not in str(rows)
    endpoint, params = request.await_args.args
    assert endpoint == "/courses"
    assert params["enrollment_type"] == "teacher"
    assert set(params["state[]"]) == {"unpublished", "available", "completed"}
    assert "enrollment_state" not in params


async def test_inventory_isolates_ambiguous_section_rows(monkeypatch):
    repeated = course(id=16, sections=course()["sections"] * 2)
    invalid = course(id=17, sections=[None])
    request = AsyncMock(return_value=[repeated, course(), invalid])
    monkeypatch.setattr(api, "fetch_all_paginated_results", request)
    held = {}
    assert await api.inventory(held=held) == {"15": api.project(course())}
    assert held == {"16": "DUPLICATE_SECTION", "17": "INVALID_SECTIONS"}
    assert await api.inventory() == {"15": api.project(course())}
    request.return_value = [repeated, course(id=16)]
    with pytest.raises(Hold, match="DUPLICATE_COURSE"):
        await api.inventory()


async def test_concluded_teacher_fallback_binds_full_single_course_view(monkeypatch):
    teacher = course(workflow_state="completed", account_id=3)
    request = AsyncMock(return_value={**teacher, "enrollments": []})
    monkeypatch.setattr(api, "make_canvas_request", request)
    monkeypatch.setattr(
        api, "fetch_all_paginated_results", AsyncMock(return_value=[teacher])
    )
    assert await api.details("15") == api.project(teacher)
    for changed in [
        {"account_id": 4},
        {"sis_course_id": "changed"},
        {"start_at": "later"},
        {"sections": [{"id": 64, "name": "A1"}]},
        {"sections": []},
        {"term": {"name": "different"}},
        {"workflow_state": "available"},
    ]:
        request.return_value = {**teacher, "enrollments": [], **changed}
        with pytest.raises(Hold, match="COURSE_MISMATCH"):
            await api.details("15")


async def test_refuse_invalid_and_duplicate_courses():
    for value in ([course(), course()], [course(id="../a")], {"error": "PRIVATE"}):
        with (
            patch.object(
                api, "fetch_all_paginated_results", AsyncMock(return_value=value)
            ),
            pytest.raises(Hold) as error,
        ):
            await api.inventory()
        assert "PRIVATE" not in str(error.value)


def test_journal_separate_private_artifacts_and_durable_events(tmp_path):
    with Run(tmp_path) as run:
        with run.stage("inventory") as event:
            event.finish("COMPLETE", "VERIFIED", {"input": 4, "output": 3})
    with Run(tmp_path) as restarted:
        assert restarted.id == run.id
        with pytest.raises(Hold), restarted.stage("inspect"):
            api.require(False, "BINDING_CHANGED")
    events = [load(p) for p in sorted((tmp_path / "events").glob("*.json"))]
    assert [e["stage_status"] for e in events] == [
        "RUNNING",
        "COMPLETE",
        "RUNNING",
        "HELD",
    ]
    assert len({e["event_id"] for e in events}) == 4
    assert events[0]["checkpoint"] == events[1]["checkpoint"]
    assert events[-1]["reason"] == "BINDING_CHANGED"
    assert all(
        e["usage"]["new_provider_calls"] == 0 and e["usage"]["billed_cost_usd"] is None
        for e in events
    )
    assert events[1]["elapsed_ms"] >= 0 and events[1]["stage_finished_at"] is not None
    assert events[1]["coverage"]["output"] == 3
    assert events[0]["stage_finished_at"] is None


async def test_direct_section_lookup_exposes_repeated_ids_and_refuses_course_mismatch(
    tmp_path, monkeypatch
):
    from canvas_mcp.core import course_sections

    item = {"name": "A1", "id": 63, "course_id": 15, "students": ["PRIVATE"]}
    request = AsyncMock(return_value=[item, item])
    monkeypatch.setattr(course_sections, "fetch_all_paginated_results", request)
    source = {"courses": {"15": api.project(course())}}
    with Run(tmp_path) as run:
        assert (await api.inspect_sections(run, source, ["15"]))["held"] == 1
        saved = load(tmp_path / "sections" / run.sequence / "15.json")
        assert saved["repeated_ids"] == [63] and not saved["inventory_match"]
        assert "PRIVATE" not in str(saved)
    request.return_value = [{**item, "course_id": 16}]
    with pytest.raises(ValueError, match="SECTION_COURSE_MISMATCH"):
        await course_sections.snapshot(15)
    with pytest.raises(ValueError, match="SECTION_ID_INVALID"):
        await course_sections.snapshot("15/other")
    assert request.await_count == 2
