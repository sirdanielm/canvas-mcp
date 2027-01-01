"""Independent fixtures for the local quiz MCP. No live credentials or course content."""

import io
import json
import zipfile
from unittest.mock import AsyncMock
from xml.etree import ElementTree as ET

import pytest
from fastmcp import Client

from canvas_mcp.course_history.exports import actor_hash
from canvas_mcp.course_history.journal import Hold, load
from canvas_mcp.mirror.core import ORIGIN, sha
from canvas_mcp.quiz_authoring import api, cartridge, transfer, verification
from canvas_mcp.quiz_authoring.profile import Profile
from canvas_mcp.quiz_authoring.server import EXPORTER, WRITER, build
from canvas_mcp.quiz_authoring.service import QuizService


@pytest.fixture
def draft():
    rows = [
        {
            "id": f"U1-C{i}",
            "li": "1.1",
            "kind": "mc",
            "stem": f"Choose {i}.",
            "options": [str(i), "A", "B", "C"],
            "key": "A",
            "why": "PRIVATE MODEL",
        }
        for i in range(60)
    ]
    for j in range(12):
        rows.append(
            {
                "id": f"U1-F{j}",
                "kind": "formula",
                "li": "1.2",
                "stem": f"Item {j} has `a` objects.",
                "instruction": "Enter a number.",
                "formula": "a",
                "variables": [{"name": "a", "low": "1", "high": "12", "scale": 0}],
                "margin": "absolute",
                "decimals": 0,
                "tolerance": "0",
                "sets": [
                    {"values": {"a": str(k)}, "answer": str(k)} for k in range(1, 13)
                ],
            }
        )
    rows.append(
        {
            "id": "U1-W",
            "li": "1.1",
            "kind": "written",
            "stem": "Justify.",
            "rubric": "PRIVATE MODEL",
        }
    )
    return {
        "unit": 1,
        "items": rows,
        "banks": {
            "mc": "Autumn Unit 1 Review · MC",
            "formula": "Autumn Unit 1 Review · Formula",
        },
        "pool": {
            kind: [x["id"] for x in rows if x["kind"] == kind]
            for kind in ("mc", "formula")
        },
        "quiz": {
            "name": "Unit 1 review",
            "shuffle_questions": True,
            "shuffle_answers": True,
            "show_correct_answers": False,
            "calculator_type": "scientific",
            "allowed_attempts": -1,
            "scoring_policy": "keep_highest",
            "groups": [
                {
                    "kind": kind,
                    "bank": "Autumn Unit 1 Review · " + suffix,
                    "draw": qty,
                    "each": 2,
                    "replace": False,
                }
                for kind, suffix, qty in [("mc", "MC", 13), ("formula", "Formula", 2)]
            ],
            "description": "Short quiz",
            "published": False,
            "assignment_published": False,
            "points": 30,
            "questions": 15,
            "post_to_sis": False,
            "available_from": None,
            "available_until": None,
            "due_at": None,
            "module_item": None,
        },
    }


@pytest.fixture
def profile(tmp_path, draft):
    tmp_path.chmod(0o700)
    src = tmp_path / "data.json"
    src.write_text(
        json.dumps(
            {
                "status": "LOCAL_DRAFT",
                "schema": "chemistry.common-bank.v2",
                "units": [draft],
            }
        ),
        encoding="utf-8",
    )
    src.chmod(0o600)
    cfg = tmp_path / "profile.json"
    cfg.write_text(
        json.dumps(
            {
                "origin": ORIGIN,
                "schema": 1,
                "course": "71",
                "code": "CHEM",
                "term": 3,
                "source": str(src),
                "source_sha256": sha(src.read_bytes()),
                "units": [1],
                "actor": actor_hash(4),
            }
        ),
        encoding="utf-8",
    )
    cfg.chmod(0o600)
    return Profile.read(cfg)


@pytest.fixture
def empty():
    records = {
        k: []
        for k in ("banks", "new", "classic", "assignments", "modules", "migrations")
    }
    records.update(
        permissions=dict.fromkeys(
            (
                "manage_course_content_add",
                "manage_course_content_edit",
                "read_question_banks",
                "manage_assignments_add",
            ),
            True,
        ),
        features=["quizzes_next"],
        systems=[{"type": "canvas_cartridge_importer"}],
    )
    return {"resources": records, "errors": {}}


def test_immutable_source(profile):
    profile.source.write_text("{}", encoding="utf-8")
    with pytest.raises(Hold, match="CHANGED_SOURCE"):
        profile.data(1)


def test_generated_payloads(draft):
    for mode in ("review", "common"):
        raw = cartridge.build(draft, mode, "fixture")
        assert raw == cartridge.build(draft, mode, "fixture")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            assert z.testzip() is None
            assert len(z.namelist()) == (7 if mode == "review" else 3)
            xml = {}
            for n in z.namelist():
                assert b"PRIVATE MODEL" not in z.read(n)
                if n == "course_settings/canvas_export.txt":
                    continue
                root = ET.fromstring(z.read(n))
                for elt in root.iter():
                    elt.tag = elt.tag.split("}")[-1]
                xml[n] = root
            flag = "course_settings/canvas_export.txt"
            assert flag in z.namelist()
            assert (
                xml["imsmanifest.xml"].find(f"./resources/resource[@href='{flag}']")
                is not None
            )
            assert all(
                s == flag or not s.startswith("course_settings/") for s in z.namelist()
            )
            ob = {
                e.get("ident"): e
                for doc in xml.values()
                for e in doc.findall("objectbank")
            }
            assert sorted(len(b.findall("item")) for b in ob.values()) == (
                [12, 60] if mode == "review" else [73]
            )
            assert sum(len(b.findall(".//var_set")) for b in ob.values()) == 144
            assert all(
                (b.get("canvas_item_bank") == "true") == (mode == "review")
                for b in ob.values()
            )
            meta = [e for n, e in xml.items() if n.endswith("assessment_meta.xml")]
            if mode == "common":
                assert not meta
                assert b"[a]" in b"".join(z.read(n) for n in z.namelist())
                continue
            assert len(meta) == 1
            q = meta[0]
            assert (
                q.findtext("available") == "false"
                and q.findtext("published") == "false"
            )
            assert q.findtext("assignment/workflow_state") == "unpublished"
            assert q.findtext("assignment/post_to_sis") == "false"
            assert q.findtext("assignment/points_possible") == "30.0"
            assert q.find("due_at") is None
            groups = [g for e in xml.values() for g in e.findall(".//selection")]
            assert [
                (
                    len(ob[g.findtext("sourcebank_ref")].findall("item")),
                    g.findtext("selection_number"),
                    g.findtext("selection_extension/points_per_item"),
                )
                for g in groups
            ] == [(60, "13", "2.0"), (12, "2", "2.0")]


@pytest.mark.parametrize(
    "policy",
    [
        None,
        "all",
        "create_assignment",
        "none",
        WRITER + ",create_module",
        WRITER,
        EXPORTER,
        WRITER + "," + EXPORTER,
    ],
)
async def test_registry(policy, profile):
    mcp = await build(QuizService(profile), policy)
    async with Client(mcp) as client:
        expected = {"inspect_quiz_drafts", "inspect_quiz_export"} | (
            {policy} if policy in {WRITER, EXPORTER} else set()
        )
        tools = await client.list_tools()
        assert {t.name for t in tools} == expected
        for tool in tools:
            assert bool(tool.annotations.read_only_hint) == tool.name.startswith(
                "inspect_"
            )
        result = await client.call_tool(
            "inspect_quiz_drafts", {"course_id": "72", "unit": 1}
        )
        assert result.structured_content["reason"] == "OUTSIDE_OPERATOR_SCOPE"


async def test_two_phase_and_resume(profile, empty, monkeypatch, draft):
    monkeypatch.setattr(api, "inventory", AsyncMock(return_value=empty))
    monkeypatch.setattr(api, "check_binding", AsyncMock())
    migration = {
        "id": 91,
        "user_id": 4,
        "migration_type": "canvas_cartridge_importer",
        "workflow_state": "pre_processing",
        "pre_attachment": {
            "upload_url": "https://storage.instructure.com/put",
            "upload_params": {"key": "PRIVATE_TOKEN"},
        },
    }
    req = AsyncMock(return_value=migration)
    monkeypatch.setattr(transfer, "make_canvas_request", req)
    upload = AsyncMock(return_value={"id": 88})
    monkeypatch.setattr(transfer, "upload_file_to_storage", upload)
    monkeypatch.setattr(api, "get", AsyncMock(return_value=migration))

    async def invoke(token=None):
        return await QuizService(profile, write_enabled=True).execute(
            "71", 1, "common", token
        )

    staged = await invoke()
    assert staged["status"] == "PREVIEW"
    assert (await invoke("a" * 64))["status"] == "HELD" and not req.await_count
    token = staged["preview_sha256"]
    assert (await invoke(token))["status"] == "PENDING"
    assert req.await_count == upload.await_count == 1
    assert req.await_args.args == ("post", "/courses/71/content_migrations")
    spec = req.await_args.kwargs
    assert spec["retry_rate_limits"] is False and spec["use_form_data"]
    assert spec["data"]["selective_import"] == "true"
    assert "settings[source_course_id]" not in spec["data"]
    migration.update(
        workflow_state="waiting_for_select",
        migration_issues_count=0,
        attachment={
            "display_name": spec["data"]["pre_attachment[name]"],
            "size": int(spec["data"]["pre_attachment[size]"]),
        },
    )
    empty["resources"]["migrations"] = [migration]

    tag = cartridge.resource_tag(draft, "common", profile.scope_digest())
    prop = (
        "copy[assessment_question_banks][id_"
        + cartridge.xid(tag, cartridge.common_name(draft))
        + "]"
    )

    async def selective(path, params=None):
        if not params:
            return [{"type": "assessment_question_banks", "count": 1}]
        return [
            {
                "title": "Autumn Unit 1 · Core common bank",
                "property": prop,
            }
        ]

    monkeypatch.setattr(api, "many", selective)
    empty["resources"]["migrations"] = [{**migration, "workflow_state": "running"}]
    assert (await invoke())["step"] == "AWAIT_STABLE_SELECTION"
    empty["resources"]["migrations"] = [migration]
    assert (await invoke(token))["status"] == "HELD"
    next_call = await invoke()
    assert next_call["step"] == "IMPORT"
    send = next_call["preview_sha256"]
    assert (await invoke(send))["status"] == "PENDING"
    assert req.await_args.args == ("put", "/courses/71/content_migrations/91")
    assert req.await_args.kwargs["data"] == {prop: "1"}
    assert (await invoke(send))["status"] == "UNKNOWN"
    migration["workflow_state"] = "completed"
    monkeypatch.setattr(
        verification,
        "readback",
        AsyncMock(return_value={"status": "VERIFIED", "count": 73}),
    )
    assert (await invoke(send))["status"] == "VERIFIED"
    assert req.await_count == 2 and upload.await_count == 1
    events = [load(x) for x in (profile.root / "events").glob("*.json")]
    assert len({e["run_id"] for e in events}) == 1
    assert len({e["sequence_id"] for e in events}) == 9
    assert len(events) == 18
    assert {e["stage_status"] for e in events} == {
        "RUNNING",
        "COMPLETE",
        "PENDING",
        "HELD",
        "UNKNOWN",
    }
    assert all(
        e["usage"]["new_provider_calls"] == 0 and e["usage"]["billed_cost_usd"] is None
        for e in events
    )
    assert all(
        e["elapsed_ms"] >= 0 and e["utc_at"] >= e["stage_started_at"]
        for e in events
        if e["phase"] == "END"
    )
    assert all(
        b"PRIVATE_TOKEN" not in x.read_bytes() for x in profile.root.rglob("*.json")
    )


async def test_file_only_conversion_replacement_once(profile, empty, monkeypatch):
    monkeypatch.setattr(api, "inventory", AsyncMock(return_value=empty))
    monkeypatch.setattr(api, "check_binding", AsyncMock())
    m = {
        "id": 100,
        "user_id": 4,
        "migration_type": transfer.IMPORTER,
        "pre_attachment": {
            "upload_url": "https://storage.instructure.com/put",
            "upload_params": {},
        },
    }
    req = AsyncMock(return_value=m)
    upload = AsyncMock(return_value={"id": 42})
    monkeypatch.setattr(transfer, "make_canvas_request", req)
    monkeypatch.setattr(transfer, "upload_file_to_storage", upload)
    monkeypatch.setattr(api, "get", AsyncMock(return_value=m))
    monkeypatch.setattr(
        api, "many", AsyncMock(return_value=[{"type": "attachments", "count": 1}])
    )

    async def invoke(t=None):
        return await QuizService(profile, write_enabled=True).execute(
            "71", 1, "common", t
        )

    build = cartridge.build
    monkeypatch.setattr(cartridge, "build", lambda *args: b"old package")
    assert (await invoke((await invoke())["preview_sha256"]))["status"] == "PENDING"
    settings = req.await_args.kwargs["data"]
    m.update(
        workflow_state="waiting_for_select",
        migration_issues_count=0,
        attachment={
            "display_name": settings["pre_attachment[name]"],
            "size": int(settings["pre_attachment[size]"]),
        },
    )
    empty["resources"]["migrations"] = [m]
    assert (await invoke())["reason"] == "EXTRA_CONTENT"
    monkeypatch.setattr(cartridge, "build", build)
    preview = await invoke()
    assert preview["step"] == "REPLACE_FILE_ONLY_STAGE"
    token = preview["preview_sha256"]
    empty["resources"]["modules"].append({"id": 1})
    assert (await invoke(token))["reason"] == "COURSE_CHANGED_DURING_STAGE"
    empty["resources"]["modules"].clear()
    assert (await invoke(token))["status"] == "PENDING"
    assert req.await_args.args == ("put", "/courses/71/content_migrations/100")
    assert req.await_args.kwargs["data"]["selective_import"] == "true"
    assert (await invoke(token))["reason"] == "PACKAGE_ATTACHMENT_MISMATCH"
    assert req.await_count == upload.await_count == 2
    path = profile.root / "unit-1-common"
    assert (
        load(path / "replacement/intent.json")["previous"]
        == load(path / "intent.json")["package"]
    )


async def test_quiz_projection_is_verified_but_not_imported_twice(
    profile, draft, monkeypatch
):
    tag = cartridge.resource_tag(draft, "review", profile.scope_digest())
    quiz = cartridge.xid(tag, "quiz")
    aid = cartridge.xid(quiz, "assignment")

    def row(t, title, ident):
        return {
            "title": title,
            "property": f"copy[{t}][id_{ident}]",
            "migration_id": ident,
        }

    tree = {
        "assessment_question_banks": [
            row("assessment_question_banks", n, cartridge.xid(tag, n))
            for n in draft["banks"].values()
        ],
        "quizzes": [row("quizzes", draft["quiz"]["name"], quiz)],
        "assignments": [row("assignments", draft["quiz"]["name"], aid)],
    }

    async def children(path, params=None):
        if params:
            return tree[params["type"]]
        return [{"type": k, "count": len(v)} for k, v in tree.items()]

    monkeypatch.setattr(api, "many", children)
    selection = await transfer.select(profile, draft, "review", "10")
    assert len(selection) == 3 and all("assignments" not in k for k in selection)
    tree["assignments"][0]["linked_resource"] = {
        "type": "quizzes",
        "migration_id": "different",
    }
    with pytest.raises(Hold, match="DIFFERENT_BACKING_QUIZ"):
        await transfer.select(profile, draft, "review", "10")
    tree["quizzes"][0]["property"] = "copy[quizzes][id_other]"
    with pytest.raises(Hold, match="INVALID_COPY_PROPERTY"):
        await transfer.select(profile, draft, "review", "10")


@pytest.fixture
def draws(draft):
    return [
        {
            "id": i,
            "entry_type": "Bank",
            "points_possible": 2,
            "properties": {"sample_num": draw},
            "entry": {
                "title": draft["banks"][kind],
                "id": 100 + i,
                "item_entry_count": size,
                "entry_count": size,
                "archived": False,
            },
        }
        for i, (kind, size, draw) in enumerate(
            [("mc", 60, 13), ("formula", 12, 2)], start=1
        )
    ]


@pytest.mark.parametrize(
    "issue",
    ["sample", "size", "title", "duplicate", "archived", "points", "count", "unlinked"],
)
def test_real_group_contract(draws, draft, issue):
    assert [item["draw"] for item in verification.verify_draws(draft, draws[::-1])] == [
        13,
        2,
    ]
    if issue == "sample":
        draws[0]["properties"]["sample_num"] = 13.1
    if issue == "size":
        draws[1]["entry"]["item_entry_count"] = 11
    if issue == "title":
        draws[0]["entry"]["title"] = "other"
    if issue == "duplicate":
        draws[1]["entry"]["id"] = 101
    if issue == "archived":
        draws[0]["entry"]["archived"] = True
    if issue == "points":
        draws[1]["points_possible"] = 1
    if issue == "count":
        draws.pop()
    if issue == "unlinked":
        draws[0]["entry_type"] = "Item"
    with pytest.raises(Hold):
        verification.verify_draws(draft, draws)


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        "before",
        "after",
        "quiz",
        "post",
        "options",
        "time",
        "blank",
        "unrestricted",
        "shown",
        "absent",
        "missing_answer",
        "null_view",
        "malformed",
        "numeric",
    ],
)
async def test_readback_checks_both_visibility_flags(
    profile, draft, draws, empty, monkeypatch, invalid
):
    a = {
        "name": draft["quiz"]["name"],
        "id": 82,
        "published": False,
        "is_quiz_lti_assignment": True,
        "course_id": 71,
        "post_to_sis": False,
        "submission_types": ["external_tool"],
        "points_possible": 30,
    }
    b = a.copy()
    q = {
        "title": a["name"],
        "id": a["id"],
        "published": False,
        "points_possible": 30,
        "quiz_settings": {
            "result_view_settings": {
                "result_view_restricted": True,
                "display_item_correct_answer": False,
            },
            "shuffle_answers": True,
            "shuffle_questions": True,
            "calculator_type": "scientific",
            "multiple_attempts": {
                "score_to_keep": "highest",
                "multiple_attempts_enabled": True,
                "attempt_limit": False,
            },
        },
    }
    if invalid in ("before", "after", "quiz"):
        {"before": a, "after": b, "quiz": q}[invalid]["published"] = True
    if invalid == "post":
        b["post_to_sis"] = True
    if invalid == "time":
        a["lock_at"] = "2030"
    if invalid == "options":
        q["quiz_settings"]["shuffle_answers"] = False
    view = q["quiz_settings"]["result_view_settings"]
    if invalid == "unrestricted":
        view["result_view_restricted"] = False
    if invalid == "shown":
        view["display_item_correct_answer"] = True
    if invalid == "absent":
        del q["quiz_settings"]["result_view_settings"]
    if invalid == "missing_answer":
        del view["display_item_correct_answer"]
    if invalid == "null_view":
        q["quiz_settings"]["result_view_settings"] = None
    if invalid == "malformed":
        view["result_view_restricted"] = "true"
    if invalid == "numeric":
        view["display_item_correct_answer"] = 0
    if invalid == "blank":
        draws.clear()
    get = AsyncMock(side_effect=[a, q, b])
    many = AsyncMock(return_value=draws)
    monkeypatch.setattr(api, "get", get)
    monkeypatch.setattr(api, "many", many)
    r = empty["resources"]
    r.update(assignments=[a], new=[q])
    before = {"assignments": [], "new": []}
    if invalid in (None, "blank"):
        result = await verification.review(profile, draft, r, before)
        assert result["status"] == ("HELD" if invalid else "VERIFIED")
        assert not result["assignment_published"] and not result["published"]
        if invalid is None:
            assert result["answer_visibility"] == view
        assert get.await_count == 3
        many.assert_awaited_once_with("/courses/71/quizzes/82/items", api_root="quiz")
    else:
        with pytest.raises(Hold) as caught:
            await verification.review(profile, draft, r, before)
        if invalid not in ("before", "after", "quiz", "post", "options", "time"):
            assert caught.value.code == "REVIEW_ANSWER_VISIBILITY"


@pytest.mark.parametrize("unknown", [False, True])
async def test_export_is_selective_once_only(profile, empty, monkeypatch, unknown):
    from types import SimpleNamespace

    from canvas_mcp.course_history.journal import save
    from canvas_mcp.quiz_authoring import audit

    monkeypatch.setattr(api, "inventory", AsyncMock(return_value=empty))
    monkeypatch.setattr(api, "check_binding", AsyncMock())
    monkeypatch.setattr(audit.exports, "previous", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        audit, "get_config", lambda: SimpleNamespace(canvas_api_token="not-real")
    )

    async def imported(*args, **kwargs):
        return {"size": 201, "sha256": "b" * 64}

    monkeypatch.setattr(audit.archive, "collect", imported)
    monkeypatch.setattr(
        audit.roundtrip,
        "compare",
        lambda p, path: [{"header_matches_live": False, "pool_items": 72}],
    )
    review = {
        "status": "VERIFIED",
        "assignment_id": "121",
        "answer_visibility": {
            "result_view_restricted": True,
            "display_item_correct_answer": False,
        },
        "groups": [{"bank_id": "5"}, {"bank_id": "6"}],
    }
    monkeypatch.setattr(verification, "review", AsyncMock(return_value=review))
    profile.root.mkdir(mode=0o700)
    folder = profile.root / "unit-1-review"
    save(
        folder / "intent.json",
        {
            "unit": 1,
            "scope": profile.scope_digest(),
            "before": {},
            "course": "71",
            "part": "review",
        },
    )
    save(folder / "created.json", {"migration": "17"})
    save(
        folder / "verified.json",
        {"scope": profile.scope_digest(), "migration": "17", "result": review},
    )
    submit = AsyncMock(
        return_value={
            "id": "201",
            "course_id": "71",
            "user_id": "4",
            "export_type": "common_cartridge",
        }
    )
    if unknown:
        submit.side_effect = Hold("UNCERTAIN_RESPONSE", uncertain=True)
    monkeypatch.setattr(transfer, "request", submit)
    preview = await audit.execute(profile, "71")
    assert preview["status"] == "PREVIEW" and not submit.await_count, preview
    digest = preview["preview_sha256"]
    assert (await audit.execute(profile, "71", digest))["reason"] == "OPERATOR_REQUIRED"
    assert (await audit.execute(profile, "71", "x" * 64, enabled=True))[
        "reason"
    ] == "STALE_OR_DIFFERENT_PREVIEW"
    assert not submit.await_count
    response = await audit.execute(profile, "71", digest, enabled=True)
    assert response["status"] == ("UNKNOWN" if unknown else "PENDING")
    follow = await audit.execute(profile, "71")
    assert follow["status"] == ("UNKNOWN" if unknown else "DOWNLOADED")
    if not unknown:
        assert follow["warning"] == "EXPORT_TOTAL_DIFFERS_FROM_LIVE"
    submit.assert_awaited_once_with(
        "post",
        "/courses/71/content_exports",
        {
            "export_type": "common_cartridge",
            "select[assignments][]": ["121"],
            "skip_notifications": "true",
        },
    )
    monkeypatch.setattr(
        verification, "review", AsyncMock(side_effect=Hold("REVIEW_ANSWER_VISIBILITY"))
    )
    assert (await audit.execute(profile, "71")) == {
        "status": "HELD",
        "reason": "REVIEW_ANSWER_VISIBILITY",
    }
    assert submit.await_count == 1
    monkeypatch.setattr(verification, "review", AsyncMock(return_value=review))
    review["groups"][0]["bank_id"] = "20"
    assert (await audit.execute(profile, "71"))[
        "reason"
    ] == "CHANGED_AFTER_VERIFICATION"


async def test_unconfirmed_post_not_replayed(profile, empty, monkeypatch):
    monkeypatch.setattr(api, "inventory", AsyncMock(return_value=empty))
    monkeypatch.setattr(api, "check_binding", AsyncMock())
    req = AsyncMock(return_value={"error": "response lost"})
    monkeypatch.setattr(transfer, "make_canvas_request", req)
    service = QuizService(profile, write_enabled=True)
    preview = await service.execute("71", 1, "review")
    token = preview["preview_sha256"]
    assert (await service.execute("71", 1, "review", token))["status"] == "UNKNOWN"
    assert (await service.execute("71", 1, "review", token))[
        "reason"
    ] == "RECONCILE_MIGRATION_CREATION"
    assert req.await_count == 1
    assert (profile.root / "unit-1-review/intent.json").exists()


async def test_live_form_encoding(monkeypatch):
    from types import SimpleNamespace
    from urllib.parse import parse_qs

    import httpx

    from canvas_mcp.core import client as cm

    seen = []

    async def handler(request):
        seen.append(
            (request.method, request.url.path, parse_qs(request.content.decode()))
        )
        return httpx.Response(200, json={"id": 88})

    cfg = SimpleNamespace(
        canvas_api_url="https://canvas.example/api/v1",
        canvas_api_token="sample",
        max_concurrent_requests=1,
        api_timeout=1,
        log_api_requests=False,
        enable_data_anonymization=False,
        anonymization_debug=False,
    )
    monkeypatch.setattr("canvas_mcp.core.config.get_config", lambda: cfg)
    monkeypatch.setattr(cm, "get_request_credentials", lambda: None)
    monkeypatch.setattr(cm, "is_http_request_active", lambda: False)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(cm, "_get_http_client", lambda: client)
        await transfer.request(
            "post",
            "/courses/71/content_exports",
            {"select[assignments][]": ["12", "23"], "skip_notifications": "true"},
        )
        await transfer.request(
            "put", "/courses/71/content_migrations/4", {"copy[quizzes][id_abc]": "1"}
        )
    assert seen == [
        (
            "POST",
            "/api/v1/courses/71/content_exports",
            {"select[assignments][]": ["12", "23"], "skip_notifications": ["true"]},
        ),
        (
            "PUT",
            "/api/v1/courses/71/content_migrations/4",
            {"copy[quizzes][id_abc]": ["1"]},
        ),
    ]


def test_bank_checks_decimal_inputs_results_and_key(draft):
    q = next(x for x in draft["items"] if x["kind"] == "formula")
    row = {
        "id": 88,
        "assessment_question_bank_id": 44,
        "question_name": "LI 1.2 · " + q["id"],
        "points_possible": 2,
        "question_type": "calculated_question",
        "question_text": "<p>Item 0 has [a] objects.</p><p>Enter a number.</p>",
        "formulas": [{"formula": "a"}],
        "answer_tolerance": "0.0",
        "formula_decimal_places": 0,
        "variables": [{"name": "a", "min": 1, "max": 12, "scale": 0}],
        "answers": [
            {"weight": 100, "variables": [{"name": "a", "value": i}], "answer": i}
            for i in range(12, 0, -1)
        ],
    }
    assert verification.compare_bank([row], [q], "44")["count"] == 1
    row["answers"][3]["answer"] = 88
    with pytest.raises(Hold, match="BANK_NUMERIC_VALUES"):
        verification.compare_bank([row], [q], "44")
    q = draft["items"][0]
    r = {
        "id": 89,
        "assessment_question_bank_id": 44,
        "question_name": "LI 1.1 · " + q["id"],
        "points_possible": 2,
        "question_type": "multiple_choice_question",
        "question_text": q["stem"],
        "answers": [
            {"html": "<p>" + s + "</p>", "weight": 100 if i == 0 else 0}
            for i, s in enumerate(q["options"])
        ],
    }
    assert verification.compare_bank([r], [q], "44")["count"] == 1
    r["answers"][1]["weight"] = 100
    with pytest.raises(Hold, match="BANK_KEY"):
        verification.compare_bank([r], [q], "44")


@pytest.mark.parametrize(
    "change",
    ["clean", "points", "link", "key", "formula", "visibility", "hidden", "answer"],
)
def test_selective_export_check(profile, draft, tmp_path, change):
    from canvas_mcp.quiz_authoring import roundtrip

    with zipfile.ZipFile(
        io.BytesIO(cartridge.build(draft, "review", profile.scope_digest()))
    ) as z:
        data = {k: z.read(k) for k in z.namelist()}
    # Synthetic exporter adds its result visibility fields. It may zero out
    # the summary while retaining the actual scoring on bank draws.
    for name, raw in data.items():
        if name.endswith("assessment_meta.xml"):
            root = ET.fromstring(raw)
            ET.SubElement(root, "result_view_restricted").text = "true"
            ET.SubElement(root, "display_item_correct_answer").text = (
                "true" if change == "hidden" else "false"
            )
            if change == "visibility":
                root.find("{*}assignment/{*}workflow_state").text = "published"
            if change == "points":
                for field in root.findall(".//{*}points_possible"):
                    field.text = "0.0"
            data[name] = ET.tostring(root)
        if not name.endswith(".xml.qti"):
            continue
        root = ET.fromstring(raw)
        for e in root.iter():
            e.tag = e.tag.split("}")[-1]
        if change == "link" and root.find("assessment") is not None:
            root.find(".//sourcebank_ref").text = "missing"
        if change == "key" and root.find(".//varequal") is not None:
            root.find(".//varequal").text = "wrong"
        if change == "formula" and root.find(".//formula") is not None:
            root.find(".//formula").text = "a+1"
        if change == "answer" and root.find(".//var_set") is not None:
            root.find(".//var_set/answer").text = "1000"
        data[name] = ET.tostring(root)
    result = tmp_path / "export.imscc"
    with zipfile.ZipFile(result, "w") as out:
        for k, v in data.items():
            out.writestr(k, v)
    if change in {"points", "clean"}:
        checks = roundtrip.compare(profile, result)
        assert len(checks) == 1
        actual = checks[0]
        assert actual["pool_items"] == 72 and actual["numeric_sets"] == 144
        assert actual["distinct_draws"] == actual["simulated_draws"] == 1000
        assert (
            actual["header_matches_live"] == (change == "clean")
            and actual["group_points"] == 30
        )
    else:
        with pytest.raises(Hold):
            roundtrip.compare(profile, result)


@pytest.mark.parametrize(
    "flag", ["public", "published", "actor", "course", "teacher", "term"]
)
async def test_draft_binding_must_match(profile, monkeypatch, flag):
    course = {
        "id": 71,
        "course_code": "CHEM",
        "enrollment_term_id": 3,
        "workflow_state": "unpublished",
        "is_public": False,
        "enrollments": [{"type": "teacher"}],
    }
    if flag == "public":
        course["is_public"] = True
    if flag == "course":
        course["id"] = 70
    if flag == "teacher":
        course["enrollments"] = [{"type": "student"}]
    if flag == "published":
        course["workflow_state"] = "available"
    if flag == "term":
        course["enrollment_term_id"] = 7
    monkeypatch.setattr(
        api, "resolve_numeric_course_id", AsyncMock(return_value=("71", None))
    )
    monkeypatch.setattr(
        api, "actor", AsyncMock(return_value=actor_hash(10 if flag == "actor" else 4))
    )
    monkeypatch.setattr(api, "get", AsyncMock(return_value=course))
    with pytest.raises(Hold):
        await api.check_binding(profile)


@pytest.mark.parametrize(
    "item", ["assignments", "new", "classic", "banks", "migrations"]
)
async def test_duplicate_or_busy_course_held(item, profile, empty, monkeypatch):
    empty["resources"][item] = [
        {
            "id": 9,
            "title": "U1Q unit 1 review quiz",
            "name": "Unit 1 Quiz",
            "workflow_state": "running",
        }
    ]
    monkeypatch.setattr(api, "inventory", AsyncMock(return_value=empty))
    sender = AsyncMock()
    monkeypatch.setattr(transfer, "request", sender)
    result = await QuizService(profile, write_enabled=True).execute(
        "71", 1, "review", "0" * 64
    )
    assert result["status"] == "HELD" and result["reason"] in (
        "EXISTING_BANK",
        "EXISTING_QUIZ",
        "OTHER_IMPORT_IN_PROGRESS",
    )
    assert sender.await_count == 0


@pytest.mark.parametrize(
    "url",
    [
        "http://example.edu/",
        "https://demo.instructure.com.evil.invalid/",
        "https://unapproved.example/",
        "https://x@y.instructure.com/",
        "https://a.instructure.com:8080/",
    ],
)
def test_storage_is_restricted(url):
    assert not transfer.storage(url)


@pytest.mark.parametrize("legacy", [False, True])
def test_live_visibility_receipts_are_append_only(profile, legacy):
    from canvas_mcp.course_history.journal import save

    folder = profile.root / "unit-1-review"
    view = {"result_view_restricted": True, "display_item_correct_answer": False}
    original = {"status": "VERIFIED", "quiz_id": "123", "points": 30}
    updated = {**original, "answer_visibility": view}
    receipt = folder / "verified.json"
    extra = folder / "verified-live.json"
    save(
        receipt,
        {
            "at": "2027-01-01T00:00:00+00:00",
            "scope": profile.scope_digest(),
            "migration": "23",
            "result": original if legacy else updated,
        },
    )
    body = receipt.read_bytes()
    with pytest.raises(Hold, match="WRONG_VERIFICATION_SCOPE"):
        transfer.check_verified(profile, folder, "22", updated)
    with pytest.raises(Hold, match="CHANGED_AFTER_VERIFICATION"):
        transfer.check_verified(profile, folder, "23", {**updated, "points": 31})
    with pytest.raises(Hold, match="CHANGED_AFTER_VERIFICATION"):
        transfer.check_verified(profile, folder, "23", {**updated, "status": "HELD"})
    assert not extra.exists()
    transfer.check_verified(profile, folder, "23", updated)
    assert extra.exists() is legacy
    if legacy:
        assert load(extra)["prior_sha256"] == sha(body)
    bound = extra if legacy else receipt
    assert load(bound)["result"] == updated
    saved = bound.read_bytes()
    transfer.check_verified(profile, folder, "23", updated)
    with pytest.raises(Hold, match="CHANGED_AFTER_VERIFICATION"):
        transfer.check_verified(
            profile,
            folder,
            "23",
            {
                **updated,
                "answer_visibility": {**view, "display_item_correct_answer": 0},
            },
        )
    assert bound.read_bytes() == saved
    assert receipt.read_bytes() == body
