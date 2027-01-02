"""Preview and reconcile narrowly scoped official course names and codes."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..mirror.core import ORIGIN, encoded, now, sha
from . import api
from .api import Row
from .journal import Hold, Run, load, require, save

TAG = re.compile(r"^([FS][0-9]{2}) · ")
SEASON = re.compile(r"\b([0-9]{2})/([0-9]{2}) S([12])$")


def item(before: Row, spec: Row) -> Row:
    require(set(spec) == {"label", "title", "archive"}, "UNEXPECTED_SCOPE")
    mode = spec["label"]
    name = spec["title"]
    archive = spec["archive"]
    require(
        type(archive) is bool and mode in ("course", "none"),
        "INVALID_SCOPE",
    )
    require(
        isinstance(name, str)
        and name == name.strip()
        and 0 < len(name) < 60
        and name.isprintable(),
        "INVALID_TITLE",
    )
    code = before["code"]
    require(isinstance(code, str) and code and code.isprintable(), "BAD_COURSE_CODE")
    if mode != "none":
        match = TAG.match(name)
        if not match:
            raise Hold("SEMESTER_REQUIRED")
        prefix = match[0]
        tag = match[1]
        semester = SEASON.search(before["term"] or "")
        if semester:
            require(
                tag == ("F" + semester[1] if semester[3] == "1" else "S" + semester[2]),
                "TERM_MISMATCH",
            )
        for text in (before["name"], code):
            require(not TAG.match(text) or text.startswith(prefix), "ALREADY_TAGGED")
        if mode == "course" and not code.startswith(prefix):
            code = prefix + code
    else:
        require(archive, "NO_ACTION")
    return {"before": before, **spec, "code": code}


def plan(source: Row, selection: Row) -> Row:
    require(source["origin"] == ORIGIN and 0 < len(selection) <= 100, "PLAN_INVALID")
    jobs: dict[str, Row] = {}
    for cid, spec in selection.items():
        require(api.numeric(cid) == cid and cid in source["courses"], "UNKNOWN_COURSE")
        old = source["courses"][cid]
        require(
            old["id"] == cid
            and old["sections"] is not None
            and old["term_id"] is not None,
            "INCOMPLETE_COURSE",
        )
        jobs[cid] = item(old, spec)
    codes = [j["code"] for j in jobs.values() if j["label"] == "course"]
    other_codes = {
        row["code"]
        for cid, row in source["courses"].items()
        if cid not in jobs or jobs[cid]["label"] != "course"
    }
    require(
        len(set(codes)) == len(codes) and not other_codes.intersection(codes),
        "CODE_COLLISION",
    )
    return {"schema": 1, "origin": ORIGIN, "actor": source["actor"], "jobs": jobs}


def check_plan(root: Path, source: Row, expected: str) -> Row:
    require(re.fullmatch(r"[0-9a-f]{64}", expected), "INVALID_DIGEST")
    data = load(root / "plans" / (expected + ".json"))
    require(sha(encoded(data)) == expected, "PLAN_DIGEST_CHANGED")
    specs = {
        key: {k: j[k] for k in ("label", "title", "archive")}
        for key, j in data["jobs"].items()
    }
    require(data == plan(source, specs), "PLAN_SCOPE_CHANGED")
    return data


def official(job: Row) -> Row:
    before: Row = job["before"]
    if job["label"] == "course":
        return {**before, "name": job["title"], "code": job["code"]}
    return before


async def audit(run: Run, jobs: dict[str, Row]) -> Row:
    """Read the teacher list again, including unchanged courses. Never repair drift."""
    with run.stage("audit_labels") as event:
        fresh = await api.inventory()
        results: dict[str, Row] = {}
        for cid, job in jobs.items():
            live = fresh.get(cid)
            expected = official(job)
            fields = (
                sorted(k for k in expected if expected[k] != live.get(k))
                if live is not None
                else ["unavailable"]
            )
            results[cid] = {
                "job": sha(encoded(job)),
                "observed": live,
                "differences": fields,
            }
        output = run.root / "audits" / (run.sequence + ".json")
        save(output, {"at": now(), "results": results})
        require(load(output)["results"] == results, "AUDIT_READBACK_FAILED")
        held = sum(bool(r["differences"]) for r in results.values())
        counts = {"verified": len(results) - held, "held": held}
        if held:
            event.reason = "LIVE_STATE_CHANGED"
        event.finish(
            "HELD" if held else "COMPLETE", "MISMATCH" if held else "VERIFIED", counts
        )
        return counts


async def change(run: Run, job: Row) -> str:
    before = job["before"]
    cid = api.numeric(before["id"])
    mode = job["label"]
    require(mode == "course", "LABEL_NOT_SELECTED")
    expected = official(job)
    path = run.root / "labels" / cid
    intent = path / "intent.json"
    done = path / "verified.json"
    binding = sha(encoded(job))
    live = await api.details(cid)
    require(live == before or live == expected, "COURSE_CHANGED")
    actual = live == expected
    if done.exists():
        record = load(done)
        require(
            record["job"] == binding and actual and record["after"] == live,
            "SAVED_LABEL_CHANGED",
        )
        return "SKIPPED"
    if intent.exists():
        require(load(intent)["job"] == binding, "PREVIOUS_INTENT")
        if not actual:
            raise Hold("PREVIOUS_SEND_UNVERIFIED", uncertain=True)
    if not actual:
        rights = await api.permissions(cid)
        require(rights.get("update_course_details") is True, "COURSE_LOCKED")
        endpoint = "/courses/" + cid
        form = {
            k: expected[f]
            for k, f in [("course[name]", "name"), ("course[course_code]", "code")]
            if expected[f] != before[f]
        }
        save(
            intent,
            {
                "job": binding,
                "at": now(),
                "before": before,
                "mode": mode,
            },
        )
        result = await api.make_canvas_request(
            "put", endpoint, data=form, use_form_data=True, retry_rate_limits=False
        )
        refused: Hold | None = None
        try:
            api.checked(result, sent=True)
        except Hold as exc:
            refused = exc
        try:
            live = await api.details(cid)
            actual = live == expected
        except Hold as exc:
            raise Hold("READBACK_UNKNOWN", uncertain=True) from exc
        if not actual:
            raise refused or Hold("LABEL_READBACK_MISMATCH", uncertain=True)
    save(
        done,
        {
            "job": binding,
            "at": now(),
            "after": live,
            "mode": mode,
            "intent_found": intent.exists(),
        },
    )
    return "COMPLETE" if intent.exists() else "SKIPPED"


async def apply_labels(run: Run, jobs: dict[str, Row], mode: str) -> Row:
    counts: dict[str, Any] = {"verified": 0, "reused": 0, "held": 0, "unknown": 0}
    for cid, job in jobs.items():
        if job["label"] != mode:
            continue
        try:
            with run.stage("label_" + mode, cid) as event:
                status = await change(run, job)
                reused = int(status == "SKIPPED")
                event.finish(status, "VERIFIED", {"verified": 1, "reused": reused})
                counts["verified"] += 1
                counts["reused"] += reused
        except Hold as exc:
            counts["held"] += 1
            counts["unknown"] += int(exc.uncertain)
    return counts
