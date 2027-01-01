"""One opt-in, selective export of the verified draft quizzes for offline inspection."""

from __future__ import annotations

from ..core.config import get_config
from ..course_history import cartridge as archive
from ..course_history import exports
from ..course_history.api import numeric
from ..course_history.journal import Hold, Run, load, require, save
from ..mirror.core import encoded, now, sha
from . import api, roundtrip, transfer, verification
from .profile import Profile, Row


async def scope(p: Profile) -> Row:
    """Select only assignments bound to this profile's completed live receipts."""
    ids: list[str] = []
    seen: set[str] = set()
    snap = await api.inventory(p, p.units[0])
    require(not snap["errors"], "INCOMPLETE_INVENTORY")
    for n in p.units:
        d = p.data(n)
        root = transfer.current_path(p, n, "review")
        if (root / "replacement/intent.json").exists():
            root = root / "replacement"
        stored = load(root / "verified.json")
        intent = load(root / "intent.json")
        require(
            stored["scope"] == intent["scope"] == p.scope_digest(),
            "WRONG_VERIFICATION_SCOPE",
        )
        require(
            intent["part"] == "review"
            and intent["unit"] == n
            and intent["course"] == p.course,
            "WRONG_CHECKPOINT",
        )
        actual = await verification.review(p, d, snap["resources"], intent["before"])
        require(
            actual["status"] == "VERIFIED" and actual == stored["result"],
            "CHANGED_AFTER_VERIFICATION",
        )
        ids.append(numeric(actual["assignment_id"]))
        seen.update(numeric(b["bank_id"]) for b in actual["groups"])
    require(
        len(ids) == len(set(ids)) == len(p.units) and len(seen) == len(ids) * 2,
        "DUPLICATE_RESOURCE",
    )
    return {
        "before": {"id": p.course, "course_code": p.code, "term": p.term},
        "label": None,
        "archive": True,
        "scope": p.scope_digest(),
        "assignments": ids,
    }


async def export(p: Profile, run: Run, job: Row, digest: str | None) -> Row:
    base = exports.folder(run, p.course)
    intent = base / "export-intent.json"
    accepted = base / "export-accepted.json"
    if accepted.exists():
        result = await archive.collect(
            run, job, p.actor, get_config().canvas_api_token, start=False
        )
        # Keep the original bytes and any header discrepancies. Sampling is local.
        with run.stage("quiz_export_compare", p.course) as event:
            checks = roundtrip.compare(p, base / "course.imscc")
            evidence = {
                "scope": p.scope_digest(),
                "package_sha256": result["sha256"],
                "checks": checks,
            }
            receipt = base / "quiz-comparison.json"
            if not receipt.exists():
                save(receipt, {**evidence, "at": now(), "sequence": run.sequence})
            recorded = load(receipt)
            require(
                all(recorded[k] == v for k, v in evidence.items()),
                "DIFFERENT_EXPORT_COMPARISON",
            )
            mismatches = sum(not r["header_matches_live"] for r in checks)
            event.finish(
                "COMPLETE",
                "VERIFIED",
                {
                    "quizzes": len(checks),
                    "questions": sum(r["pool_items"] for r in checks),
                    "export_total_warnings": mismatches,
                },
            )
        return {
            "status": "DOWNLOADED",
            "checks": checks,
            "warning": "EXPORT_TOTAL_DIFFERS_FROM_LIVE" if mismatches else None,
            "export_id": numeric(load(accepted)["id"]),
            "assignments": len(job["assignments"]),
            "bytes": result["size"],
            "package_sha256": result["sha256"],
        }
    previous = await exports.previous(p.course, p.actor)
    if intent.exists():
        raise Hold("RECONCILE_EXPORT", uncertain=True)
    require(
        all(r["state"] in ("exported", "failed", "deleted") for r in previous),
        "EXISTING_JOB",
    )
    payload = {
        "export_type": exports.CARTRIDGE,
        "skip_notifications": "true",
        "select[assignments][]": job["assignments"],
    }
    preview = sha(encoded([job, payload, previous]))
    if digest is None:
        return {
            "status": "PREVIEW",
            "step": "EXPORT",
            "preview_sha256": preview,
            "assignment_ids": job["assignments"],
            "skip_notifications": True,
        }
    require(preview == digest, "STALE_OR_DIFFERENT_PREVIEW")
    await api.check_binding(p)
    binding = sha(encoded(job))
    save(
        intent,
        {
            "at": now(),
            "before": job["before"],
            "actor": p.actor,
            "job": binding,
            "assignments": job["assignments"],
            "prior": previous,
            "sequence": run.sequence,
        },
    )
    result = await transfer.request("post", exports.endpoint(p.course), payload)
    try:
        identity = exports.bound(result, p.course, p.actor)
        require(identity not in {h["id"] for h in previous}, "EXPORT_ID_REUSED")
        save(
            accepted,
            {
                "at": now(),
                "id": identity,
                "job": binding,
                "actor": p.actor,
                "state": result.get("workflow_state"),
            },
        )
    except Exception as exc:
        raise Hold("RECONCILE_EXPORT", uncertain=True) from exc
    return {"status": "PENDING", "step": "EXPORT", "export_id": identity}


async def execute(
    p: Profile, course_id: str, digest: str | None = None, *, enabled: bool = False
) -> Row:
    try:
        p.target(course_id, p.units[0])
        require(digest is None or enabled, "OPERATOR_REQUIRED")
        with (
            Run(p.root) as run,
            run.stage(
                "quiz_verification_export"
                if digest is not None
                else "quiz_verification_check"
            ) as e,
        ):
            job = await scope(p)
            result = await export(p, run, job, digest)
            state = result["status"]
            e.finish(
                "PENDING" if state == "PENDING" else "COMPLETE",
                {
                    "PENDING": "ACCEPTED",
                    "PREVIEW": "UNVERIFIED",
                    "DOWNLOADED": "VERIFIED",
                }[state],
                {"assignments": len(p.units), "downloads": int(state == "DOWNLOADED")},
            )
            return result
    except Hold as exc:
        return {"status": "UNKNOWN" if exc.uncertain else "HELD", "reason": exc.code}
    except BlockingIOError:
        return {"status": "HELD", "reason": "ANOTHER_CALL_IN_PROGRESS"}
    except Exception:
        return {
            "status": "UNKNOWN" if digest is not None else "HELD",
            "reason": "INSPECT_JOURNAL",
        }
