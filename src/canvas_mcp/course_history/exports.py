"""Native Common Cartridge exports. Only dispatch after an exact local preview."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from ..mirror.core import ORIGIN, encoded, now, sha
from . import api
from .api import Row, numeric
from .journal import Hold, Run, load, require, save
from .labels import official

CARTRIDGE = "common_cartridge"
PENDING = {
    "created",
    "exporting",
    "queued",
    "waiting",
    "pre_processing",
    "waiting_for_external_tool",
}


def actor_hash(user: object) -> str:
    return sha((ORIGIN + "/" + numeric(user)).encode())


def endpoint(cid: str) -> str:
    return "/courses/" + numeric(cid) + "/content_exports"


def bound(row: Row, cid: str, actor: str) -> str:
    require(
        row.get("export_type") == CARTRIDGE
        and str(row.get("course_id")) == cid
        and actor_hash(row.get("user_id")) == actor,
        "EXPORT_BINDING",
    )
    return numeric(row.get("id"))


async def previous(cid: str, actor: str) -> list[Row]:
    history = api.checked(await api.fetch_all_paginated_results(endpoint(cid)), list)
    found = []
    for row in history:
        require(
            isinstance(row, dict) and str(row.get("course_id", cid)) == cid,
            "EXPORT_HISTORY_INVALID",
        )
        if (
            row.get("export_type") != CARTRIDGE
            or actor_hash(row.get("user_id")) != actor
        ):
            continue
        found.append(
            {
                "id": numeric(row["id"]),
                "state": row.get("workflow_state"),
                "created": row.get("created_at"),
                "available": bool(row.get("attachment")),
            }
        )
    require(len({r["id"] for r in found}) == len(found), "DUPLICATE_EXPORT")
    return found


def folder(run: Run, cid: str) -> Path:
    return run.root / "courses" / numeric(cid)


async def survey(run: Run, jobs: dict[str, Row], actor: str) -> Row:
    counts: Counter[str] = Counter()
    for cid, job in jobs.items():
        if not job["archive"]:
            continue
        try:
            with run.stage("export_inventory", cid) as event:
                history = await previous(cid, actor)
                save(
                    folder(run, cid) / "checks" / (run.sequence + ".json"),
                    {"at": now(), "prior": history},
                )
                counts["checked"] += 1
                counts["prior"] += len(history)
                counts["available"] += sum(v["available"] for v in history)
                counts["pending"] += sum(v["state"] in PENDING for v in history)
                event.finish(
                    "COMPLETE", "VERIFIED", {"courses": 1, "prior": len(history)}
                )
        except Hold as exc:
            counts["held"] += 1
            counts[exc.code] += 1
    return dict(counts)


async def submit(run: Run, job: Row, actor: str, *, start: bool) -> str:
    cid = numeric(job["before"]["id"])
    require(job["archive"] is True, "ARCHIVE_NOT_SELECTED")
    base = folder(run, cid)
    intent = base / "export-intent.json"
    accepted = base / "export-accepted.json"
    binding = sha(encoded(job))
    if accepted.exists():
        record = load(accepted)
        original = load(intent)
        require(
            record["job"] == binding
            and record["actor"] == original["actor"] == actor
            and original["job"] == binding
            and original["before"] in (job["before"], official(job)),
            "EXPORT_BINDING",
        )
        return numeric(record["id"])
    if intent.exists():
        # No idempotency key is supported. Never infer ownership from recency alone.
        reconciliation = await previous(cid, actor)
        save(
            base / "checks" / (run.sequence + "-reconcile.json"),
            {"at": now(), "prior": reconciliation},
        )
        raise Hold("RECONCILE_EXPORT", uncertain=True)
    require(start, "NO_ACCEPTED_EXPORT")
    fresh = await api.details(cid)
    require(fresh in (job["before"], official(job)), "COURSE_CHANGED")
    history = await previous(cid, actor)
    require(
        all(h["state"] in ("exported", "failed", "deleted") for h in history),
        "EXISTING_JOB",
    )
    # An early teaching-term package cannot establish end-of-term coverage.
    for record in history:
        if record["available"]:
            try:
                created = datetime.fromisoformat(record["created"])
                end = datetime.fromisoformat(fresh["term_end"])
                require(
                    created < end < datetime.fromisoformat(now()),
                    "PREVIOUS_DOWNLOAD_REVIEW",
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise Hold("PREVIOUS_DOWNLOAD_REVIEW") from exc
    save(
        intent,
        {
            "job": binding,
            "actor": actor,
            "before": fresh,
            "at": now(),
            "prior": history,
        },
    )
    result = await api.make_canvas_request(
        "post",
        endpoint(cid),
        data={"export_type": CARTRIDGE, "skip_notifications": "true"},
        use_form_data=True,
        retry_rate_limits=False,
    )
    try:
        api.checked(result, sent=True)
    except Hold as exc:
        save(
            base / "export-response.json",
            {"at": now(), "reason": exc.code, "unknown": exc.uncertain},
        )
        raise
    try:
        identity = bound(result, cid, actor)
        require(identity not in {h["id"] for h in history}, "EXPORT_ID_REUSED")
    except Hold as exc:
        raise Hold("UNBOUND_EXPORT_RESPONSE", uncertain=True) from exc
    save(
        accepted,
        {
            "job": binding,
            "actor": actor,
            "id": identity,
            "at": now(),
            "state": result.get("workflow_state"),
        },
    )
    return identity


async def status(cid: str, identity: str, actor: str) -> Row:
    data = api.checked(
        await api.make_canvas_request("get", endpoint(cid) + "/" + numeric(identity))
    )
    require(bound(data, cid, actor) == identity, "EXPORT_ID_MISMATCH")
    return dict(data)


async def dispatch(run: Run, job: Row, actor: str, *, start: bool) -> str:
    cid = job["before"]["id"]
    with run.stage("export_request", cid) as event:
        reused = (folder(run, cid) / "export-accepted.json").exists()
        identity = await submit(run, job, actor, start=start)
        event.finish(
            "SKIPPED" if reused else "PENDING",
            "ACCEPTED",
            {"jobs": 1, "reused": int(reused), "new": int(not reused)},
        )
    return identity


async def request_pair(run: Run, jobs: dict[str, Row], actor: str) -> Row:
    require(
        1 <= len(jobs) <= 2 and all(j["archive"] for j in jobs.values()),
        "REQUEST_ONE_OR_TWO",
    )
    counts: Counter[str] = Counter()
    for job in jobs.values():
        try:
            await dispatch(run, job, actor, start=True)
            counts["accepted"] += 1
        except Hold as exc:
            counts["held"] += 1
            counts[exc.code] += 1
    return dict(counts)
