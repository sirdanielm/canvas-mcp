"""Separate personal names from changes to course properties."""

from unittest.mock import AsyncMock

import pytest

from canvas_mcp.course_history import api, nicknames
from canvas_mcp.course_history.journal import Hold, Run, load, save
from canvas_mcp.mirror.core import ORIGIN, encoded, sha
from tests.test_course_history import course


def prepare(monkeypatch):
    before = api.project(course())
    monkeypatch.setattr(api, "personal_details", AsyncMock(return_value=before))
    monkeypatch.setattr(
        api, "permissions", AsyncMock(return_value={"update_course_details": False})
    )
    return {
        "before": before,
        "prior": "My old title",
        "nickname": "F18 · Astronomy · Sec 2",
    }


def test_personal_plans_have_separate_digest_rebuild_and_length_checks(tmp_path):
    source = {
        "origin": ORIGIN,
        "actor": "self",
        "courses": {"15": api.project(course())},
    }
    prior = {"inventory": sha(encoded(source)), "names": {"15": None}}
    with Run(tmp_path) as run:
        save(tmp_path / "nicknames-before.json", prior)
        for invalid in ("", "a" * 60, "old\nnew", {"label": "course"}):
            with pytest.raises(Hold):
                nicknames.plan(source, prior, {"15": invalid})
        digest = nicknames.preview(run, source, {"15": "F18 · Astronomy"})["sha256"]
        checked = nicknames.checked(tmp_path, source, digest)
        assert checked["action"] == "personal_nickname"
        assert checked["jobs"]["15"]["before"]["code"] == "SciA1"
        with pytest.raises(Hold):
            nicknames.checked(tmp_path, {**source, "actor": "other"}, digest)


async def test_personal_endpoint_only_rechecks_lock_and_readback(monkeypatch, tmp_path):
    job = prepare(monkeypatch)
    name = job["nickname"]
    monkeypatch.setattr(
        nicknames, "listed", AsyncMock(side_effect=[{"15": job["prior"]}, {"15": name}])
    )
    record = {"course_id": 15, "name": "Science", "nickname": name}
    calls = AsyncMock(side_effect=[record, record, record])
    monkeypatch.setattr(api, "make_canvas_request", calls)
    with Run(tmp_path) as run:
        assert not await nicknames.change(run, "15", job, "self")
        assert await nicknames.change(run, "15", job, "self")
        assert (
            load(tmp_path / "personal" / "15" / "intent.json")["prior"] == job["prior"]
        )
    assert [c.args for c in calls.await_args_list] == [
        (m, "/users/self/course_nicknames/15") for m in ("put", "get", "get")
    ]
    assert calls.await_args_list[0].kwargs == {
        "data": {"nickname": name},
        "use_form_data": True,
        "retry_rate_limits": False,
    }


@pytest.mark.parametrize(
    "permission,prior",
    [(True, "My old title"), (None, "My old title"), (False, "Browser edit")],
)
async def test_no_write_on_permission_or_personal_edit_conflict(
    tmp_path, monkeypatch, permission, prior
):
    job = prepare(monkeypatch)
    monkeypatch.setattr(
        api,
        "permissions",
        AsyncMock(return_value={"update_course_details": permission}),
    )
    monkeypatch.setattr(nicknames, "listed", AsyncMock(return_value={"15": prior}))
    request = AsyncMock()
    monkeypatch.setattr(api, "make_canvas_request", request)
    with Run(tmp_path) as run, pytest.raises(Hold):
        await nicknames.change(run, "15", job, "self")
    request.assert_not_awaited()


async def test_hold_ambiguous_nickname_without_replay(tmp_path, monkeypatch):
    job = prepare(monkeypatch)
    monkeypatch.setattr(
        nicknames, "listed", AsyncMock(return_value={"15": job["prior"]})
    )
    calls = AsyncMock(
        side_effect=[{"error": "unexpected"}, {"course_id": 99, "nickname": "Other"}]
    )
    monkeypatch.setattr(api, "make_canvas_request", calls)
    for _ in range(2):
        with Run(tmp_path) as run, pytest.raises(Hold) as exc:
            await nicknames.change(run, "15", job, "self")
        assert exc.value.uncertain
    assert calls.await_count == 2
    assert not (tmp_path / "personal" / "15" / "verified.json").exists()


async def test_repeated_embedded_section_requires_independent_agreement(monkeypatch):
    fields = {"id": 63, "course_id": 15, "name": "A1"}
    embedded = course(sections=[fields, fields])
    monkeypatch.setattr(api, "make_canvas_request", AsyncMock(return_value=embedded))
    monkeypatch.setattr(
        api, "inventory", AsyncMock(return_value={"15": api.project(course())})
    )
    separate = AsyncMock(return_value=[fields])
    monkeypatch.setattr(api, "fetch_all_paginated_results", separate)
    with pytest.raises(Hold, match="DUPLICATE_SECTION"):
        await api.details("15")
    assert (await api.personal_details("15")) == api.project(course())
    for unexpected in [
        [fields, fields],
        [{**fields, "id": 80}],
        [{**fields, "name": "edited"}],
        [{**fields, "course_id": 16}],
    ]:
        separate.return_value = unexpected
        with pytest.raises(Hold):
            await api.personal_details("15")
