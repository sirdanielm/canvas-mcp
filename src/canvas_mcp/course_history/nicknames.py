"""Personal names for locked teaching courses. Never writes to a course endpoint."""

from __future__ import annotations

import re
from pathlib import Path

from ..mirror.core import ORIGIN, encoded, now, sha
from . import api
from .api import Row, numeric
from .journal import Hold, Run, load, require, save

ENDPOINT = "/users/self/course_nicknames"


async def listed() -> dict[str, str]:
    rows = api.checked(await api.fetch_all_paginated_results(ENDPOINT), list)
    result = {}
    for row in rows:
        cid = numeric(row["course_id"])
        require(
            cid not in result and isinstance(row.get("nickname"), str),
            "BAD_NICKNAME_LIST",
        )
        result[cid] = row["nickname"]
    return result


async def survey(run: Run, source: Row) -> Row:
    with run.stage("nickname_inventory") as event:
        original = await listed()
        records = {}
        for cid in source["courses"]:
            records[cid] = original.get(cid)
        path = run.root / "nicknames-before.json"
        require(not path.exists(), "NICKNAME_INVENTORY_EXISTS")
        snapshot = {
            "inventory": sha(encoded(source)),
            "observed": now(),
            "names": records,
        }
        save(path, snapshot)
        require(load(path) == snapshot, "INVENTORY_READBACK_FAILED")
        counts = {
            "courses": len(records),
            "existing": sum(bool(n) for n in records.values()),
        }
        event.finish("COMPLETE", "VERIFIED", counts)
        return counts


def plan(source: Row, prior: Row, selection: Row) -> Row:
    require(
        source["origin"] == ORIGIN and prior["inventory"] == sha(encoded(source)),
        "INVENTORY_CHANGED",
    )
    require(
        0 < len(selection) <= 100 and set(selection) <= source["courses"].keys(),
        "INVALID_SCOPE",
    )
    jobs = {}
    for cid, name in selection.items():
        old = source["courses"][cid]
        require(
            numeric(cid) == old["id"]
            and old["sections"] is not None
            and old["term_id"] is not None,
            "INCOMPLETE_COURSE",
        )
        require(
            isinstance(name, str)
            and name == name.strip()
            and name.isprintable()
            and 0 < len(name) < 60,
            "INVALID_NICKNAME",
        )
        jobs[cid] = {"before": old, "prior": prior["names"][cid], "nickname": name}
    display = [
        selection.get(cid) or prior["names"][cid] or item["name"]
        for cid, item in source["courses"].items()
    ]
    require(
        all(display.count(name) == 1 for name in selection.values()),
        "NICKNAME_COLLISION",
    )
    return {
        "schema": 1,
        "action": "personal_nickname",
        "actor": source["actor"],
        "origin": ORIGIN,
        "jobs": jobs,
    }


def checked(root: Path, source: Row, digest: str) -> Row:
    require(re.fullmatch(r"[0-9a-f]{64}", digest), "INVALID_DIGEST")
    data = load(root / "nickname-plans" / (digest + ".json"))
    require(sha(encoded(data)) == digest, "PLAN_DIGEST_CHANGED")
    names = {cid: job["nickname"] for cid, job in data["jobs"].items()}
    require(
        data == plan(source, load(root / "nicknames-before.json"), names),
        "PLAN_SCOPE_CHANGED",
    )
    return data


def preview(run: Run, source: Row, selection: Row) -> Row:
    with run.stage("preview_nicknames") as event:
        data = plan(source, load(run.root / "nicknames-before.json"), selection)
        digest = sha(encoded(data))
        path = run.root / "nickname-plans" / (digest + ".json")
        if not path.exists():
            save(path, data)
        checked(run.root, source, digest)
        counts = {"courses": len(data["jobs"])}
        event.finish("COMPLETE", "VERIFIED", counts)
        return {"status": "PREVIEW_ONLY", "sha256": digest, **counts}


async def verify_one(cid: str, job: Row) -> None:
    readback = api.checked(
        await api.make_canvas_request("get", ENDPOINT + "/" + numeric(cid))
    )
    require(
        numeric(readback.get("course_id")) == cid
        and readback.get("name") == job["before"]["name"]
        and readback.get("nickname") == job["nickname"],
        "NICKNAME_READBACK_MISMATCH",
    )


async def change(run: Run, cid: str, job: Row, actor: str) -> bool:
    """Return whether the operation reused an earlier verified setting."""
    numeric(cid)
    before = job["before"]
    require(before["id"] == cid, "COURSE_MISMATCH")
    binding = sha(encoded({"actor": actor, "job": job}))
    path = run.root / "personal" / cid
    intent = path / "intent.json"
    done = path / "verified.json"
    require(await api.personal_details(cid) == before, "COURSE_CHANGED")
    current = (await listed()).get(cid)
    matched = bool(current == job["nickname"])
    if done.exists():
        require(load(done)["job"] == binding and matched, "SAVED_NICKNAME_CHANGED")
        await verify_one(cid, job)
        return True
    if intent.exists():
        require(load(intent)["job"] == binding, "PREVIOUS_INTENT")
        if not matched:
            raise Hold("PREVIOUS_SEND_UNVERIFIED", uncertain=True)
    if not matched:
        require(current == job["prior"], "NICKNAME_CHANGED")
        require(
            (await api.permissions(cid)).get("update_course_details") is False,
            "LOCK_NOT_CONFIRMED",
        )
        save(intent, {"job": binding, "at": now(), "prior": current})
        response = await api.make_canvas_request(
            "put",
            ENDPOINT + "/" + cid,
            data={"nickname": job["nickname"]},
            use_form_data=True,
            retry_rate_limits=False,
        )
        refused: Hold | None = None
        try:
            api.checked(response, sent=True)
        except Hold as exc:
            refused = exc
        try:
            await verify_one(cid, job)
        except Hold as exc:
            raise refused or Hold("NICKNAME_UNVERIFIED", uncertain=True) from exc
    else:
        await verify_one(cid, job)
    save(done, {"job": binding, "at": now(), "intent_found": intent.exists()})
    return matched


async def apply(run: Run, jobs: dict[str, Row], actor: str) -> Row:
    counts = {"verified": 0, "reused": 0, "held": 0, "unknown": 0}
    for cid, job in jobs.items():
        try:
            with run.stage("personal_nickname", cid) as event:
                reused = await change(run, cid, job, actor)
                event.finish(
                    "SKIPPED" if reused else "COMPLETE",
                    "VERIFIED",
                    {"courses": 1, "reused": int(reused)},
                )
                counts["verified"] += 1
                counts["reused"] += int(reused)
        except Hold as exc:
            counts["held"] += 1
            counts["unknown"] += int(exc.uncertain)
            counts[exc.code] = counts.get(exc.code, 0) + 1
            save(
                run.root / "personal" / cid / "holds" / (run.sequence + ".json"),
                {"at": now(), "reason": exc.code, "uncertain": exc.uncertain},
            )
    return counts


async def audit(run: Run, jobs: dict[str, Row]) -> Row:
    with run.stage("audit_nicknames") as event:
        current = await listed()
        courses = await api.inventory()
        records = {
            cid: {
                "nickname_matches": current.get(cid) == job["nickname"],
                "official_unchanged": courses.get(cid) == job["before"],
            }
            for cid, job in jobs.items()
        }
        path = run.root / "nickname-audits" / (run.sequence + ".json")
        save(path, {"at": now(), "results": records})
        require(load(path)["results"] == records, "AUDIT_READBACK_FAILED")
        held = sum(not all(v.values()) for v in records.values())
        counts = {"verified": len(records) - held, "held": held}
        if held:
            event.reason = "NICKNAME_OR_COURSE_CHANGED"
        event.finish(
            "HELD" if held else "COMPLETE", "MISMATCH" if held else "VERIFIED", counts
        )
        return counts
