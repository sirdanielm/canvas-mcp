"""Native course exports must remain non-publishing, recoverable and private."""

from unittest.mock import AsyncMock

import pytest

from canvas_mcp.course_history import api, exports, labels
from canvas_mcp.course_history.journal import Hold, Run, load
from tests.test_course_history import course


def sample():
    return labels.item(
        api.project(course()), {"label": "none", "title": "Sample", "archive": True}
    )


def prepare(monkeypatch):
    target = sample()
    monkeypatch.setattr(api, "details", AsyncMock(return_value=target["before"]))
    monkeypatch.setattr(api, "fetch_all_paginated_results", AsyncMock(return_value=[]))
    return target


async def test_default_resume_never_dispatches(tmp_path, monkeypatch):
    job = prepare(monkeypatch)
    send = AsyncMock()
    monkeypatch.setattr(api, "make_canvas_request", send)
    with Run(tmp_path) as run, pytest.raises(Hold, match="NO_ACCEPTED_EXPORT"):
        await exports.dispatch(run, job, "self", start=False)
    send.assert_not_awaited()
    assert not list(tmp_path.rglob("export-intent.json"))


async def test_export_once_then_resume_no_signed_urls(tmp_path, monkeypatch):
    target = prepare(monkeypatch)
    create = AsyncMock(
        return_value={
            "course_id": 15,
            "id": 77,
            "user_id": 65,
            "export_type": "common_cartridge",
            "workflow_state": "created",
            "progress_url": "SENSITIVE",
        }
    )
    monkeypatch.setattr(api, "make_canvas_request", create)
    for _ in range(2):
        with Run(tmp_path) as run:
            assert (
                await exports.submit(run, target, exports.actor_hash(65), start=True)
                == "77"
            )
    create.assert_awaited_once_with(
        "post",
        "/courses/15/content_exports",
        data={"export_type": "common_cartridge", "skip_notifications": "true"},
        use_form_data=True,
        retry_rate_limits=False,
    )
    assert "SENSITIVE" not in str([load(p) for p in tmp_path.rglob("*.json")])


async def test_never_repeat_unknown_or_adopt_unrelated_export(tmp_path, monkeypatch):
    target = prepare(monkeypatch)
    create = AsyncMock(return_value={"error": "PRIVATE"})
    monkeypatch.setattr(api, "make_canvas_request", create)
    for _ in range(2):
        with Run(tmp_path) as run, pytest.raises(Hold) as error:
            await exports.submit(run, target, exports.actor_hash(65), start=True)
        assert error.value.uncertain
    create.assert_awaited_once()
    assert "PRIVATE" not in str([load(p) for p in tmp_path.rglob("*.json")])


async def test_pending_export_prevents_post(tmp_path, monkeypatch):
    target = prepare(monkeypatch)
    monkeypatch.setattr(
        api,
        "fetch_all_paginated_results",
        AsyncMock(
            return_value=[
                {
                    "id": 33,
                    "user_id": 65,
                    "workflow_state": "exporting",
                    "export_type": "common_cartridge",
                    "course_id": 15,
                }
            ]
        ),
    )
    write = AsyncMock()
    monkeypatch.setattr(api, "make_canvas_request", write)
    with Run(tmp_path) as run, pytest.raises(Hold):
        await exports.submit(run, target, exports.actor_hash(65), start=True)
    write.assert_not_awaited()


def test_cartridge_requires_manifest_traversal_control_and_digest(tmp_path):
    import zipfile

    from canvas_mcp.course_history.cartridge import verify

    path = tmp_path / "test.imscc"
    with zipfile.ZipFile(path, "w") as writer:
        writer.writestr(
            "imsmanifest.xml",
            '<manifest xmlns="urn:sample"><resources><resource identifier="s"/></resources></manifest>',
        )
        writer.writestr("web_resources/a.txt", "hello")
    assert verify(path)["resources"] == 1
    with pytest.raises(Hold, match="DIGEST"):
        verify(path, "0" * 64)
    with zipfile.ZipFile(path, "a") as writer:
        writer.writestr("../outside.html", "no")
    with pytest.raises(Hold):
        verify(path)
    assert not (tmp_path.parent / "outside.html").exists()
    with zipfile.ZipFile(path, "w") as writer:
        writer.writestr("web_resources/fake.html", "not a cartridge")
    with pytest.raises(Hold):
        verify(path)


async def test_status_requires_bound_actor_course_and_job(monkeypatch):
    for swap in (
        {"course_id": 13},
        {"id": 80},
        {"user_id": 91},
        {"export_type": "zip"},
    ):
        row = {
            "export_type": "common_cartridge",
            "course_id": 15,
            "id": 77,
            "user_id": 65,
            **swap,
        }
        fake = AsyncMock(return_value=row)
        monkeypatch.setattr(api, "make_canvas_request", fake)
        with pytest.raises(Hold):
            await exports.status("15", "77", exports.actor_hash(65))
        fake.assert_awaited_once_with("get", "/courses/15/content_exports/77")
