"""Two explicit decisions on a deterministic package. No retry of a dispatched write."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from ..core.client import make_canvas_request, upload_file_to_storage
from ..course_history.api import checked, numeric
from ..course_history.exports import actor_hash
from ..course_history.journal import Hold, Run, load, private_dir, require, save
from ..mirror.core import ORIGIN, encoded, now, private_write_bytes, sha
from . import api, cartridge
from .profile import Profile, Row

IMPORTER = "canvas_cartridge_importer"
MIME = "application/zip"


def url(p: Profile) -> str:
    return f"/courses/{p.course}/content_migrations"


def validate_migration(p: Profile, value: Row, mid: str | None = None) -> str:
    require(
        value.get("migration_type") == IMPORTER
        and actor_hash(value.get("user_id")) == p.actor,
        "MIGRATION_BINDING",
    )
    current = numeric(value.get("id"))
    require(mid is None or current == mid, "MIGRATION_ID")
    return current


def storage(target: str) -> bool:
    host = urlsplit(target)
    return bool(
        host.scheme == "https"
        and not host.username
        and not host.password
        and not host.fragment
        and host.port in (None, 443)
        and host.hostname
        and (
            host.hostname == urlsplit(ORIGIN).hostname
            or host.hostname.endswith((".instructure.com", ".inscloudgate.net"))
            or re.fullmatch(
                r"(?:[a-z0-9.-]+\.)?s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com",
                host.hostname,
            )
        )
    )


def ids(rows: list[Row]) -> list[str]:
    return sorted(numeric(x.get("id")) for x in rows)


def baseline(snap: Row) -> Row:
    r = snap["resources"]
    return {
        k: ids(r[k])
        for k in ("banks", "new", "classic", "assignments", "modules", "migrations")
    }


def assert_ready(p: Profile, unit: Row, part: str, snap: Row, mid: str | None) -> None:
    n = unit["unit"]
    view = api.summary(snap, n)
    require(not view["errors"], "INCOMPLETE_INVENTORY")
    require(IMPORTER in view["importers"], "CANVAS_IMPORT_REQUIRED")
    require(
        all(
            view["permissions"].get(k) is True
            for k in (
                "manage_course_content_add",
                "manage_course_content_edit",
                "read_question_banks",
                "manage_assignments_add",
            )
        ),
        "PERMISSION_REQUIRED",
    )
    require(
        all(numeric(m["id"]) == mid for m in view["migrations"]),
        "OTHER_IMPORT_IN_PROGRESS",
    )
    if part == "review":
        require("quizzes_next" in view["quiz_features"], "NEW_QUIZZES_UNAVAILABLE")
        require(
            not any(view["matching"][k] for k in ("new", "classic", "assignments")),
            "EXISTING_QUIZ",
        )
    old = cartridge.common_name(unit)
    for b in snap["resources"]["banks"]:
        text = b.get("title", "")
        if api.matches(b, n):
            require(part == "review" and text == old, "EXISTING_BANK")


def current_path(p: Profile, n: int, part: str) -> Path:
    p.target(p.course, n)
    require(part in ("common", "review"), "INVALID_PART")
    return p.root / f"unit-{n}-{part}"


async def request(method: str, endpoint: str, data: Row) -> Row:
    try:
        return dict(
            checked(
                await make_canvas_request(
                    method,
                    endpoint,
                    data=data,
                    use_form_data=True,
                    retry_rate_limits=False,
                ),
                sent=True,
            )
        )
    except Exception as exc:
        raise Hold("CHECK_MIGRATION_HISTORY", uncertain=True) from exc


async def stage(
    p: Profile,
    run: Run,
    folder: Path,
    content: bytes,
    plan: Row,
    replace_mid: str | None = None,
) -> Row:
    digest = sha(content)
    part = plan["part"]
    n = plan["unit"]
    name = f"unit-{n}-{part}-{digest[:16]}.imscc"
    path = folder / name
    private_dir(folder)
    require(not (folder / "intent.json").exists(), "RECONCILE_PRIOR_REQUEST")
    if not path.exists():
        private_write_bytes(path, content)
    require(
        not path.is_symlink() and sha(path.read_bytes()) == digest, "CHANGED_PACKAGE"
    )
    data: Row = {
        "migration_type": IMPORTER,
        "pre_attachment[name]": name,
        "pre_attachment[size]": str(len(content)),
        "pre_attachment[content_type]": MIME,
        "selective_import": "true",
        "settings[overwrite_quizzes]": "false",
        "settings[importer_skips][]": "all_course_settings",
        "settings[import_quizzes_next]": "true" if part == "review" else "false",
    }
    await api.check_binding(p)
    save(
        folder / "intent.json",
        {**plan, "sequence": run.sequence, "at": now(), "filename": name},
    )
    result = (
        await request("put", url(p) + "/" + replace_mid, data)
        if replace_mid
        else await request("post", url(p), data)
    )
    try:
        mid = validate_migration(p, result, replace_mid)
        require(mid not in plan["before"]["migrations"], "MIGRATION_REUSED")
        save(folder / "created.json", {"migration": mid, "at": now(), "digest": digest})
        pre = result["pre_attachment"]
        require(
            storage(pre["upload_url"])
            and type(pre["upload_params"]) is dict
            and "file" not in pre["upload_params"],
            "STORAGE_BINDING",
        )
        require(
            not path.is_symlink() and sha(path.read_bytes()) == digest,
            "CHANGED_PACKAGE",
        )
        save(
            folder / "upload-intent.json",
            {"migration": mid, "at": now(), "sha256": digest},
        )
        sent = await upload_file_to_storage(
            pre["upload_url"], pre["upload_params"], str(path), name, MIME
        )
        checked(sent, sent=True)
        save(folder / "uploaded.json", {"migration": mid, "at": now()})
    except Exception as exc:
        reason = exc.code if isinstance(exc, Hold) else "CHECK_UPLOAD"
        raise Hold(reason, uncertain=True) from exc
    return {
        "status": "PENDING",
        "migration_id": mid,
        "step": "CONVERSION",
        "part": part,
    }


def selection_types(part: str) -> dict[str, int]:
    return (
        {"assessment_question_banks": 1}
        if part == "common"
        else {"assessment_question_banks": 2, "quizzes": 1}
    )


async def select(p: Profile, unit: Row, part: str, mid: str) -> Row:
    """Verify the importer's own inventory. Never pass through arbitrary copy arguments."""
    endpoint = url(p) + "/" + mid + "/selective_data"
    tree = await api.many(endpoint)
    counts = {r["type"]: r.get("count", 0) for r in tree}
    allowed = selection_types(part)
    # Canvas can list the quiz's backing assignment as its own tree node.
    # Check that projection, but import it only through its quiz.
    if part == "review" and "assignments" in counts:
        allowed["assignments"] = 1
    tag = cartridge.resource_tag(unit, part, p.scope_digest())
    quiz_ref = cartridge.xid(tag, "quiz")
    require(len(counts) == len(tree), "DUPLICATE_NODES")
    require(set(counts) <= set(allowed) | {"course_settings"}, "EXTRA_CONTENT")
    require(
        all(counts.get(k) == v for k, v in allowed.items()), "IMPORT_COUNT_MISMATCH"
    )
    wanted = cartridge.banks(unit, part)
    selected: dict[str, str] = {}
    for kind, size in allowed.items():
        entries = await api.many(endpoint, {"type": kind})
        expect = (
            set(wanted)
            if kind == "assessment_question_banks"
            else {unit["quiz"]["name"]}
        )
        require(
            size == len(entries) and {e["title"] for e in entries} == expect,
            "SELECTED_TITLES",
        )
        for entry in entries:
            prop = entry["property"]
            ident = (
                cartridge.xid(tag, entry["title"])
                if kind == "assessment_question_banks"
                else quiz_ref
            )
            if kind == "assignments":
                ident = cartridge.xid(quiz_ref, "assignment")
            require(
                prop == f"copy[{kind}][id_{ident}]"
                and entry.get("migration_id", ident) == ident,
                "INVALID_COPY_PROPERTY",
            )
            if kind == "assignments":
                ref = entry.get("linked_resource")
                require(
                    not ref
                    or (
                        ref.get("type") == "quizzes"
                        and ref.get("migration_id") == quiz_ref
                    ),
                    "DIFFERENT_BACKING_QUIZ",
                )
                continue
            if kind == "quizzes" and entry.get("linked_resource"):
                ref = entry["linked_resource"]
                require(
                    ref.get("type") == "assignments"
                    and ref.get("migration_id")
                    == cartridge.xid(quiz_ref, "assignment"),
                    "DIFFERENT_BACKING_ASSIGNMENT",
                )
            require(prop not in selected, "DUPLICATE_COPY_PROPERTY")
            selected[prop] = "1"
    return selected


async def selection_report(p: Profile, unit: Row, part: str, mid: str) -> Row:
    """Report only recognized categories and aggregate match counts. Never echo content."""
    endpoint = url(p) + "/" + mid + "/selective_data"
    nodes = await api.many(endpoint)
    allow = {
        "assessment_question_banks",
        "quizzes",
        "assignments",
        "course_settings",
        "context_modules",
        "attachments",
        "course_paces",
        "syllabus_body",
        "wiki_pages",
        "assignment_groups",
        "discussion_topics",
        "calendar_events",
        "rubrics",
        "groups",
        "context_external_tools",
        "learning_outcomes",
        "announcements",
        "tool_profiles",
    }
    summary: Row = {}
    for node in nodes:
        kind = node.get("type")
        if kind not in allow:
            summary["other"] = True
            continue
        info: Row = {
            "count": node.get("count") if isinstance(node.get("count"), int) else None
        }
        summary[kind] = info
        if kind in {
            "quizzes",
            "assignments",
            "assessment_question_banks",
            "attachments",
        }:
            children = await api.many(endpoint, {"type": kind})
            info["entries"] = len(children)
            info["matched"] = sum(
                x.get("title") in {*cartridge.banks(unit, part), unit["quiz"]["name"]}
                for x in children
            )
            info["copy_ids"] = sum(
                bool(
                    re.fullmatch(
                        r"copy\[" + kind + r"\]\[id_[a-zA-Z0-9_-]{1,120}\]",
                        x.get("property", ""),
                    )
                )
                for x in children
            )
            info["qti"] = sum(
                str(x.get("title", "")).endswith(".qti") for x in children
            )
    return summary


async def commit(
    p: Profile, run: Run, folder: Path, mid: str, selection: Row, plan: Row
) -> Row:
    await api.check_binding(p)
    save(
        folder / "import-intent.json",
        {
            "sequence": run.sequence,
            "at": now(),
            "migration": mid,
            "copy": selection,
            "sha256": sha(encoded(plan)),
        },
    )
    response = await request("put", url(p) + "/" + mid, selection)
    try:
        validate_migration(p, response, mid)
        save(folder / "requested.json", {"at": now(), "migration": mid})
    except Exception as exc:
        raise Hold("CHECK_IMPORT", uncertain=True) from exc
    return {
        "status": "PENDING",
        "migration_id": mid,
        "step": "IMPORT",
        "part": plan["part"],
    }


def preview(
    plan: Row, action: str, request_digest: str | None, selection: Row | None = None
) -> Row:
    digest = sha(encoded([plan, action, selection]))
    if request_digest is not None:
        require(
            re.fullmatch("[a-f0-9]{64}", request_digest) and request_digest == digest,
            "STALE_OR_DIFFERENT_PREVIEW",
        )
    return {
        "status": "PREVIEW",
        "step": action,
        "unit": plan["unit"],
        "part": plan["part"],
        "preview_sha256": digest,
        "questions": plan["counts"],
        "published": False,
        "assignment_published": False,
        "quiz_count": int(plan["part"] == "review"),
    }


def binding(p: Profile, unit: Row, part: str, body: bytes) -> Row:
    return {
        "scope": p.scope_digest(),
        "course": p.course,
        "unit": unit["unit"],
        "part": part,
        "counts": [len(x) for x in cartridge.banks(unit, part).values()],
        "package": sha(body),
        "published": False,
        "post_to_sis": False,
    }


def check_verified(p: Profile, folder: Path, mid: str, result: Row) -> None:
    """Compare a fresh read with an existing, immutable receipt, including pre-upgrade saves."""
    original = load(folder / "verified.json")
    require(
        original["scope"] == p.scope_digest() and original["migration"] == mid,
        "WRONG_VERIFICATION_SCOPE",
    )
    reason = "CHANGED_AFTER_VERIFICATION"
    require(result["status"] == "VERIFIED", reason)
    prior = original["result"]
    supplement = folder / "verified-live.json"
    if "answer_visibility" in result and "answer_visibility" not in prior:
        # Only a live review can supply these flags. All earlier fields must still match.
        legacy = {k: v for k, v in result.items() if k != "answer_visibility"}
        require(encoded(prior) == encoded(legacy), reason)
        evidence = {
            "prior_sha256": sha(encoded(original)),
            "scope": p.scope_digest(),
            "migration": mid,
            "result": result,
        }
        if not supplement.exists():
            save(supplement, {"at": now(), **evidence})
        recorded = load(supplement)
        require(
            all(encoded(recorded[k]) == encoded(v) for k, v in evidence.items()), reason
        )
    else:
        require(not supplement.exists() and encoded(prior) == encoded(result), reason)


async def transition(
    p: Profile, run: Run, unit: Row, part: str, snap: Row, request_digest: str | None
) -> Row:
    """One side effect phase at most. A later call has to inspect the actual server state."""
    n = unit["unit"]
    folder = current_path(p, n, part)
    retry = folder / "replacement"
    if (retry / "intent.json").exists():
        require(not (folder / "import-intent.json").exists(), "RECONCILE_PRIOR_REQUEST")
        folder = retry
    body = cartridge.build(unit, part, p.scope_digest())
    target = binding(p, unit, part, body)
    require(not snap["errors"], "INCOMPLETE_INVENTORY")
    baseline_now = baseline(snap)
    plan = {**target, "inventory": api.fingerprint(p, n, snap), "before": baseline_now}
    if not (folder / "intent.json").exists():
        assert_ready(p, unit, part, snap, None)
        review = preview(plan, "STAGE", request_digest)
        if request_digest is None:
            return review
        return await stage(p, run, folder, body, plan)

    intent = load(folder / "intent.json")
    require(
        all(intent[k] == v for k, v in target.items() if k != "package"),
        "CHANGED_AFTER_INTENT",
    )
    correcting = intent["package"] != target["package"]
    if correcting:
        require(
            folder != retry
            and not (folder / "import-intent.json").exists()
            and (folder / "uploaded.json").is_file(),
            "CHANGED_AFTER_INTENT",
        )
    if not (folder / "created.json").exists():
        raise Hold("RECONCILE_MIGRATION_CREATION", uncertain=True)
    accepted = load(folder / "created.json")
    mid = numeric(accepted["migration"])
    require(
        accepted["digest"] == intent["package"]
        and mid not in intent["before"]["migrations"],
        "MIGRATION_CORRELATION",
    )
    current = await api.get(url(p) + "/" + mid)
    validate_migration(p, current, mid)
    state = current["workflow_state"]
    note = {
        "migration_id": mid,
        "part": part,
        "unit": n,
        "migration_state": state,
        "issues": current.get("migration_issues_count"),
    }
    begun = (folder / "import-intent.json").exists()
    if state in (
        "running",
        "queued",
        "pre_processing",
        "waiting_for_external_tool",
        "created",
    ):
        return {"status": "PENDING", **note}
    if state == "failed" or current.get("migration_issues_count") != 0:
        return {"status": "HELD", "reason": "MIGRATION_REVIEW", **note}
    expected_size = len(body)
    if correcting:
        previous = folder / f"unit-{n}-{part}-{intent['package'][:16]}.imscc"
        require(
            previous.name == intent["filename"]
            and not previous.is_symlink()
            and sha(previous.read_bytes()) == intent["package"],
            "CHANGED_PACKAGE",
        )
        expected_size = previous.stat().st_size
    attached = current.get("attachment") or {}
    require(
        attached.get("display_name", attached.get("filename")) == intent["filename"]
        and attached.get("size") == expected_size,
        "PACKAGE_ATTACHMENT_MISMATCH",
    )
    if state == "waiting_for_select":
        if begun:
            raise Hold("RECONCILE_IMPORT_REQUEST", uncertain=True)
        assert_ready(p, unit, part, snap, mid)
        # The list and detail routes can advance at different times. Never
        # issue a digest across a transition between them.
        listed = [m for m in snap["resources"]["migrations"] if numeric(m["id"]) == mid]
        if len(listed) != 1 or listed[0]["workflow_state"] != state:
            return {"status": "PENDING", "step": "AWAIT_STABLE_SELECTION", **note}
        before = baseline_now.copy()
        before["migrations"] = [x for x in before["migrations"] if x != mid]
        require(before == intent["before"], "COURSE_CHANGED_DURING_STAGE")
        if correcting:
            # A different compiler version can replace an uncommitted file-only stage
            # once. Keep both versions and re-use the original migration.
            tree = await selection_report(p, unit, part, mid)
            require(
                set(tree) == {"attachments"}
                and tree["attachments"]["count"] == 1
                and tree["attachments"]["entries"] == 1,
                "CHANGED_AFTER_INTENT",
            )
            replacement = {
                **plan,
                "before": before,
                "previous": intent["package"],
                "migration_id": mid,
            }
            review = preview(replacement, "REPLACE_FILE_ONLY_STAGE", request_digest)
            if request_digest is None:
                return {**review, **note}
            return await stage(p, run, retry, body, replacement, mid)
        try:
            selected = await select(p, unit, part, mid)
        except Hold as problem:
            if request_digest is not None:
                raise
            return {
                "status": "HELD",
                "reason": problem.code,
                **note,
                "selection": await selection_report(p, unit, part, mid),
            }
        review = preview(
            {**plan, "migration_id": mid}, "IMPORT", request_digest, selected
        )
        if request_digest is None:
            return {**review, **note}
        return await commit(p, run, folder, mid, selected, plan)
    require(state == "completed" and begun, "UNEXPECTED_MIGRATION_STATE")
    from .verification import readback

    result = await readback(p, unit, part, snap, intent["before"])
    final = folder / "verified.json"
    if result.get("reason") == "EMPTY_QUIZ" and not final.exists():
        requested = datetime.fromisoformat(load(folder / "import-intent.json")["at"])
        age = (datetime.fromisoformat(now()) - requested).total_seconds()
        if 0 <= age < 300:
            return {**result, "status": "PENDING", "step": "AWAIT_BANK_LINKS", **note}
    if result["status"] == "VERIFIED":
        await api.check_binding(p)
        if final.exists():
            check_verified(p, folder, mid, result)
        else:
            save(
                final,
                {
                    "at": now(),
                    "result": result,
                    "migration": mid,
                    "scope": p.scope_digest(),
                },
            )
    return {**result, **note}
