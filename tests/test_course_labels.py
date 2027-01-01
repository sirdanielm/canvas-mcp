"""Fixed baseline, scope and replay boundaries for the course operator."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from canvas_mcp.course_history import api, labels
from canvas_mcp.course_history.journal import Hold, Run
from tests.test_course_history import course


def sample(**changes):
    old = api.project(course())
    spec = {"label": "course", "title": "S23 · Science · Teacher", "archive": True}
    return labels.item(old, {**spec, **changes})


def test_preserves_original_code_and_prevents_mismatched_or_duplicate_terms():
    assert sample()["code"] == "S23 · SciA1"
    with pytest.raises(Hold):
        sample(label="nickname")
    with pytest.raises(Hold):
        sample(title="F22 · Science · Teacher")
    with pytest.raises(Hold):
        sample(visibility="available")
    old = api.project(course(course_code="S23 · SciA1"))
    assert (
        labels.item(
            old,
            {"label": "course", "title": "S23 · Science · Teacher", "archive": False},
        )["code"]
        == old["code"]
    )


async def test_only_changed_fields_sent_once_and_verified_on_resume(
    tmp_path, monkeypatch
):
    target = sample()
    old = target["before"]
    after = {**old, "name": target["title"], "code": target["code"]}
    read = AsyncMock(side_effect=[old, after, after])
    send = AsyncMock(return_value={"id": 15})
    monkeypatch.setattr(api, "details", read)
    monkeypatch.setattr(
        api, "permissions", AsyncMock(return_value={"update_course_details": True})
    )
    monkeypatch.setattr(api, "make_canvas_request", send)
    for _ in range(2):
        with Run(tmp_path) as run:
            await labels.change(run, target)
    send.assert_awaited_once_with(
        "put",
        "/courses/15",
        data={
            "course[name]": "S23 · Science · Teacher",
            "course[course_code]": "S23 · SciA1",
        },
        use_form_data=True,
        retry_rate_limits=False,
    )
    assert read.await_count == 3


@pytest.mark.parametrize(
    "change",
    [
        {"state": "completed"},
        {"name": "Different name"},
        {"term_id": 99},
        {"sections": []},
    ],
)
async def test_conflicts_never_dispatch(tmp_path, monkeypatch, change):
    target = sample()
    monkeypatch.setattr(
        api, "details", AsyncMock(return_value={**target["before"], **change})
    )
    monkeypatch.setattr(
        api, "permissions", AsyncMock(return_value={"update_course_details": True})
    )
    send = AsyncMock()
    monkeypatch.setattr(api, "make_canvas_request", send)
    with Run(tmp_path) as run, pytest.raises(Hold):
        await labels.change(run, target)
    send.assert_not_awaited()


async def test_unknown_cannot_be_replayed(tmp_path, monkeypatch):
    target = sample()
    monkeypatch.setattr(api, "details", AsyncMock(return_value=target["before"]))
    monkeypatch.setattr(
        api, "permissions", AsyncMock(return_value={"update_course_details": True})
    )
    send = AsyncMock(return_value={"error": "sensitive request body"})
    monkeypatch.setattr(api, "make_canvas_request", send)
    for _ in range(2):
        with Run(tmp_path) as run, pytest.raises(Hold) as e:
            await labels.change(run, target)
        assert e.value.uncertain
    send.assert_awaited_once()
    assert not any(
        "sensitive request body" in p.read_text(encoding="utf-8")
        for p in tmp_path.rglob("*.json")
    )


async def test_lock_never_falls_back_to_nickname(tmp_path, monkeypatch):
    target = sample()
    monkeypatch.setattr(api, "details", AsyncMock(return_value=target["before"]))
    monkeypatch.setattr(
        api, "permissions", AsyncMock(return_value={"update_course_details": False})
    )
    send = AsyncMock()
    monkeypatch.setattr(api, "make_canvas_request", send)
    with Run(tmp_path) as run, pytest.raises(Hold, match="LOCKED"):
        await labels.change(run, target)
    send.assert_not_awaited()


async def test_audit_detects_stale_form_reversion_without_replaying(
    tmp_path, monkeypatch
):
    from canvas_mcp.course_history.journal import load

    target = sample()
    read = AsyncMock(
        side_effect=[{"15": labels.official(target)}, {"15": target["before"]}]
    )
    monkeypatch.setattr(api, "inventory", read)
    send = AsyncMock()
    monkeypatch.setattr(api, "make_canvas_request", send)
    with Run(tmp_path) as run:
        assert await labels.audit(run, {"15": target}) == {"verified": 1, "held": 0}
    with Run(tmp_path) as run:
        assert await labels.audit(run, {"15": target}) == {"verified": 0, "held": 1}
        before = load(tmp_path / "audits" / (run.sequence + ".json"))
        assert before["results"]["15"]["differences"] == ["code", "name"]
    send.assert_not_awaited()


@pytest.mark.parametrize("status", [200, 429])
async def test_http_course_form_contains_only_new_code_and_never_retries(
    tmp_path, monkeypatch, status
):
    from types import SimpleNamespace
    from urllib.parse import parse_qs

    import httpx

    from canvas_mcp.core import client

    target = sample()
    target["before"]["name"] = target["title"]
    expected = labels.official(target)
    old = target["before"]
    monkeypatch.setattr(
        api, "details", AsyncMock(side_effect=[old, expected if status == 200 else old])
    )
    monkeypatch.setattr(
        api, "permissions", AsyncMock(return_value={"update_course_details": True})
    )
    config = SimpleNamespace(
        canvas_api_url="https://canvas.example/api/v1",
        canvas_api_token="synthetic",
        max_concurrent_requests=2,
        api_timeout=1,
        log_api_requests=False,
        enable_data_anonymization=False,
        anonymization_debug=False,
    )
    monkeypatch.setattr("canvas_mcp.core.config.get_config", lambda: config)
    monkeypatch.setattr(client, "get_request_credentials", lambda: None)
    monkeypatch.setattr(client, "is_http_request_active", lambda: False)
    calls = []

    def capture(request):
        calls.append(request)
        return httpx.Response(
            status, json={"id": 15} if status == 200 else {"error": "test"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(capture)) as http:
        monkeypatch.setattr(client, "_get_http_client", lambda: http)
        with Run(tmp_path) as run:
            outcome = await labels.apply_labels(run, {"15": target}, "course")
    assert len(calls) == 1
    assert calls[0].method == "PUT" and calls[0].url.path == "/api/v1/courses/15"
    assert parse_qs(calls[0].content.decode()) == {
        "course[course_code]": ["S23 · SciA1"]
    }
    assert outcome["verified"] == int(status == 200)
    assert outcome["held"] == int(status == 429)
