"""Verify staged full-credit participation scores against a saved Canvas observation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Never
from urllib.parse import urlsplit

from .client import GradebookError
from .model import digest
from .store import Store

Row = dict[str, Any]
POSTED = "VERIFIED_POSTED"


class InvalidPacket(ValueError):
    """Only fixed, privacy-safe messages may reach the operator."""


def _unique_fields(pairs: list[tuple[str, Any]]) -> Row:
    fields: Row = {}
    for key, value in pairs:
        if key in fields:
            raise InvalidPacket("Duplicate JSON field.")
        fields[key] = value
    return fields


def _reject_constant(_: str) -> None:
    raise InvalidPacket("Invalid JSON number.")


@dataclass
class Evidence:
    """Read each requested file once and bind private receipts to the parsed bytes."""

    root: Path
    hashes: dict[str, str] = field(default_factory=dict)
    unavailable: bool = False

    def read(self, name: str) -> Any:
        path = self.root / name
        try:
            if any(
                (self.root / part).is_symlink()
                for part in (Path(name), *Path(name).parents)
            ):
                raise InvalidPacket("Evidence path is a symlink.")
            if not path.is_file():
                raise InvalidPacket("Missing evidence file.")
            raw = path.read_bytes()
            self.hashes[name] = hashlib.sha256(raw).hexdigest()
            return json.loads(
                raw,
                object_pairs_hook=_unique_fields,
                parse_float=Decimal,
                parse_constant=_reject_constant,
            )
        except (OSError, ValueError, InvalidOperation, RecursionError) as exc:
            if name not in self.hashes:
                self.unavailable = True
            if isinstance(exc, InvalidPacket):
                raise
            raise InvalidPacket("Unreadable evidence file.") from None

    def record(self, name: str) -> Row:
        data = self.read(name)
        if not isinstance(data, dict):
            raise InvalidPacket("Expected a JSON object.")
        return data

    def rows(self, name: str) -> list[Row]:
        return _rows(self.read(name))


def _rows(value: Any) -> list[Row]:
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise InvalidPacket("Expected an array of records.")
    return value


def _time(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            result = datetime.fromisoformat(value)
            if result.tzinfo is not None:
                return result.astimezone(UTC)
        except (ValueError, OverflowError):
            return None
    return None


def _points(value: Any) -> Decimal | None:
    if isinstance(value, (str, int, Decimal)) and not isinstance(value, bool):
        try:
            score = Decimal(value)
            if score.is_finite() and score >= 0:
                return score
        except (InvalidOperation, ValueError):
            return None
    return None


def _id(value: Any) -> str:
    if type(value) in (str, int) and re.fullmatch(r"[1-9][0-9]*", str(value)):
        return str(value)
    return ""


def _courses(specs: list[str]) -> dict[str, str]:
    courses: dict[str, str] = {}
    for spec in specs:
        label, _, course_id = spec.partition("=")
        if (
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", label)
            or not _id(course_id)
            or label in courses
            or course_id in courses.values()
        ):
            raise InvalidPacket("Invalid or duplicate operator course binding.")
        courses[label] = course_id
    return courses


def _origin(value: str) -> str:
    try:
        url = urlsplit(value)
        valid = (
            url.scheme == "https"
            and url.hostname
            and url.username is None
            and url.password is None
            and url.path in ("", "/")
            and not url.query
            and not url.fragment
            and not any(c.isspace() for c in value)
            and (url.port is None or url.port > 0)
        )
    except ValueError:
        valid = False
    if valid:
        return value.rstrip("/")
    raise InvalidPacket("A trusted HTTPS Canvas origin is required.")


def _validate_target(row: Row, courses: dict[str, str], staged_at: datetime) -> str:
    cid, aid, uid, sid = (
        _id(row.get(k))
        for k in ("course_id", "assignment_id", "user_id", "submission_id")
    )
    label = row.get("course")
    if (
        not isinstance(label, str)
        or courses.get(label) != cid
        or not all((cid, aid, uid, sid))
    ):
        raise InvalidPacket("Invalid staged target identity.")
    key = hashlib.sha256(f"{cid}:{aid}:{uid}".encode()).hexdigest()[:16]
    submitted = _time(row.get("submitted_at"))
    if (
        row.get("status") != "STAGED"
        or row.get("key") != key
        or not isinstance(row.get("evidence_digest"), str)
        or not re.fullmatch("[0-9a-f]{64}", row["evidence_digest"])
        or type(row.get("attempt")) is not int
        or row["attempt"] < 1
        or submitted is None
        or submitted > staged_at
    ):
        raise InvalidPacket("Invalid stage or attempt binding.")
    expected = _points(row.get("score"))
    if (
        not expected
        or expected != _points(row.get("points_possible"))
        or "current_canvas_score" not in row
        or (
            row["current_canvas_score"] is not None
            and _points(row["current_canvas_score"]) is None
        )
    ):
        raise InvalidPacket("Invalid full-credit target or baseline.")
    return key


def _stage(source: Evidence, courses: dict[str, str]) -> tuple[datetime, list[Row]]:
    receipt = source.record("verified.safe.json")
    staged_at = _time(receipt.get("at"))
    targets = source.rows("staged-targets.private.json")
    decisions = _rows(source.record("plan.private.json").get("targets"))
    if (
        staged_at is None
        or receipt.get("workbook_verified") is not True
        or receipt.get("all_existing_teacher_fields_preserved") is not True
        or type(receipt.get("staged")) is not int
        or receipt["staged"] != len(targets)
        or type(receipt.get("held")) is not int
        or receipt["held"] != len(decisions) - len(targets)
    ):
        raise InvalidPacket(
            "Stage receipt and plan counts or preservation flags disagree."
        )

    planned: dict[str, Row] = {}
    held_keys: set[str] = set()
    for decision in decisions:
        status = decision.get("status")
        if not isinstance(status, str) or not status:
            raise InvalidPacket("Missing plan decision.")
        if status == "STAGED":
            key = _validate_target(decision, courses, staged_at)
            if key in planned:
                raise InvalidPacket("Duplicate staged plan target.")
            planned[key] = decision
        else:
            held_keys.add(str(decision.get("key", "")))
            ids = [
                _id(decision.get(k)) for k in ("course_id", "assignment_id", "user_id")
            ]
            if all(ids):
                held_keys.add(hashlib.sha256(":".join(ids).encode()).hexdigest()[:16])
    if held_keys.intersection(planned):
        raise InvalidPacket("Conflicting staged and held decisions.")
    for target in targets:
        key = _validate_target(target, courses, staged_at)
        original = planned.pop(key, None)
        if original is None or any(
            k not in target or target[k] != v for k, v in original.items()
        ):
            raise InvalidPacket("Target differs from its stage plan or is duplicated.")
        if any(
            field in target and field not in original
            for field in ("enrollment_id", "course_section_id")
        ):
            raise InvalidPacket("Enrollment binding differs from its stage plan.")
    if planned:
        raise InvalidPacket("Staged target is missing.")
    return staged_at, targets


@dataclass(frozen=True)
class Snapshot:
    source: Evidence
    archive: bool
    started: datetime | None
    finished: datetime

    @classmethod
    def from_receipt(
        cls,
        source: Evidence,
        courses: dict[str, str],
        staged_courses: set[str],
        origin: str,
    ) -> Snapshot:
        archive = any(
            (source.root / name).exists() or (source.root / name).is_symlink()
            for name in ("ARCHIVE-READBACK.safe.json", "manifest.safe.json")
        )
        if archive:
            proof = source.record("ARCHIVE-READBACK.safe.json")
            meta = source.record("manifest.safe.json")
            if (
                proof.get("status") != "VERIFIED"
                or proof.get("assignment_endpoint_scope_complete") is not True
                or any(
                    row.get("capture_id") != source.root.absolute().name
                    for row in (meta, proof)
                )
            ):
                raise InvalidPacket("Incomplete or mismatched archive readback.")
            finished = _time(meta.get("finished_at"))
        else:
            meta = source.record("get-receipt.safe.json")
            count = meta.get("courses")
            if type(count) is not int:
                raise InvalidPacket("Invalid targeted GET course count.")
            if "scope_courses" in meta:
                labels = meta["scope_courses"]
                if (
                    not isinstance(labels, list)
                    or not all(isinstance(c, str) for c in labels)
                    or count != len(labels)
                    or count != len(staged_courses)
                    or set(labels) != staged_courses
                ):
                    raise InvalidPacket(
                        "Targeted GET scope differs from the staged courses."
                    )
            elif count != len(courses):
                raise InvalidPacket(
                    "Legacy GET course count differs from the operator bindings."
                )
            finished = _time(meta.get("at"))
        started = _time(meta.get("started_at"))
        if (
            finished is None
            or ((archive or "started_at" in meta) and started is None)
            or (started is not None and started > finished)
            or meta.get("origin", origin) != origin
        ):
            raise InvalidPacket("Invalid snapshot origin or observation interval.")
        return cls(source, archive, started, finished)

    def course_rows(
        self, course: str, cid: str, origin: str
    ) -> tuple[list[Row], list[Row]]:
        if self.archive:
            binding = self.source.record(f"{course}/gradebook-verified.private.json")
            if binding.get("origin") != origin or _id(binding.get("course_id")) != cid:
                raise InvalidPacket("Archive course binding differs.")
            return (
                self.source.rows(f"{course}/assignments.json"),
                self.source.rows(f"{course}/active-enrollments-verified.private.json"),
            )
        return (
            self.source.rows(f"{course}-assignments.private.json"),
            self.source.rows(f"{course}-roster.private.json"),
        )

    def submissions(self, course: str, aid: str) -> list[Row]:
        path = (
            f"{course}/submissions/{aid}.private.json"
            if self.archive
            else f"{course}-{aid}.private.json"
        )
        rows = self.source.rows(path)
        if any(_id(s.get("assignment_id")) != aid for s in rows):
            raise InvalidPacket("Submission endpoint contains a different assignment.")
        return rows


def _group(rows: list[Row], key: str) -> dict[str, list[Row]]:
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        identity = row[key] if key == "course" else _id(row.get(key))
        groups[identity].append(row)
    return groups


def _score_state(target: Row, sub: Row, staged_at: datetime, snapshot: Snapshot) -> str:
    if "excused" not in sub or (
        sub["excused"] is not None and sub["excused"] is not False
    ):
        return "HOLD_EXCUSAL"
    redo = sub.get("redo_request")
    if (
        sub.get("assignment_visible") is not True
        or (redo is not None and redo is not False)
        or sub.get("custom_grade_status_id") is not None
    ):
        return "HOLD_PROTECTED_STATUS"
    required = {
        "score",
        "entered_score",
        "posted_at",
        "workflow_state",
        "grade_matches_current_submission",
    }
    if not required <= sub.keys():
        return "HOLD_INCOMPLETE_READBACK"
    expected, original = _points(target["score"]), _points(
        target["current_canvas_score"]
    )
    assert expected is not None  # verified full-credit stage
    official, entered = _points(sub["score"]), _points(sub["entered_score"])
    if (official is None and sub["score"] is not None) or (
        entered is None and sub["entered_score"] is not None
    ):
        return "HOLD_INCOMPLETE_READBACK"
    if any(v is not None and v > expected for v in (original, official, entered)):
        return "HOLD_HIGHER_SCORE"
    posted_at = _time(sub["posted_at"])
    graded_at = _time(sub.get("graded_at"))
    if sub.get("graded_at") is not None and (
        graded_at is None or graded_at > snapshot.finished
    ):
        return "HOLD_GRADING_TIME"
    if snapshot.started is None:
        # An event returned in this row establishes a lower bound for its GET.
        events = (posted_at, graded_at)
        if not any(
            t is not None and staged_at <= t <= snapshot.finished for t in events
        ):
            return "OBSERVATION_INTERVAL_UNPROVEN"
    if official == entered == expected:
        if (
            sub["workflow_state"] != "graded"
            or sub["grade_matches_current_submission"] is not True
        ):
            return "HOLD_GRADE_ATTEMPT"
        if sub["posted_at"] is None:
            return "GRADED_UNPOSTED"
        if posted_at is None or posted_at > snapshot.finished:
            return "HOLD_POSTING_TIME"
        return POSTED
    if official == original and entered in (original, None):
        return "PENDING_ORIGINAL_GRADE"
    return "HOLD_SCORE_CHANGED"


def _compare(
    target: Row,
    assignments: list[Row],
    enrollments: list[Row],
    submissions: list[Row],
    id_counts: Counter[str],
    origin: str,
    staged_at: datetime,
    snapshot: Snapshot,
) -> str:
    cid, aid = str(target["course_id"]), str(target["assignment_id"])
    if (
        len(assignments) != 1
        or _id(assignments[0].get("course_id")) != cid
        or assignments[0].get("html_url") != f"{origin}/courses/{cid}/assignments/{aid}"
    ):
        return "HOLD_ASSIGNMENT_BINDING"
    if _points(assignments[0].get("points_possible")) != _points(target["score"]):
        return "HOLD_POINTS_CHANGED"
    for target_field, roster_field in (
        ("enrollment_id", "id"),
        ("course_section_id", "course_section_id"),
    ):
        if target_field in target:
            binding = _id(target[target_field])
            enrollments = [
                e
                for e in enrollments
                if binding and _id(e.get(roster_field)) == binding
            ]
    if len(enrollments) != 1:
        return "HOLD_ENROLLMENT"
    sid = str(target["submission_id"])
    if (
        len(submissions) != 1
        or _id(submissions[0].get("id")) != sid
        or id_counts[sid] != 1
        or _id(submissions[0].get("course_id", cid)) != cid
    ):
        return "HOLD_SUBMISSION_BINDING"
    sub = submissions[0]
    if (
        type(sub.get("attempt")) is not int
        or sub["attempt"] != target["attempt"]
        or _time(sub.get("submitted_at")) != _time(target["submitted_at"])
    ):
        return "HOLD_ATTEMPT_CHANGED"
    return _score_state(target, sub, staged_at, snapshot)


def _read_course(
    snapshot: Snapshot,
    course: str,
    cid: str,
    targets: list[Row],
    origin: str,
    staged_at: datetime,
) -> dict[str, str]:
    try:
        assignments, roster = snapshot.course_rows(course, cid, origin)
    except InvalidPacket:
        return {t["key"]: "HOLD_COURSE_EVIDENCE" for t in targets}
    by_assignment = _group(assignments, "id")
    active = _group(
        [
            row
            for row in roster
            if _id(row.get("course_id")) == cid
            and row.get("type") == "StudentEnrollment"
            and row.get("enrollment_state") == "active"
        ],
        "user_id",
    )
    outcomes = {}
    for aid, batch in _group(targets, "assignment_id").items():
        try:
            records = snapshot.submissions(course, aid)
        except InvalidPacket:
            outcomes.update({t["key"]: "HOLD_ASSIGNMENT_EVIDENCE" for t in batch})
            continue
        submissions = _group(records, "user_id")
        ids = Counter(_id(s.get("id")) for s in records)
        for t in batch:
            uid = str(t["user_id"])
            outcomes[t["key"]] = _compare(
                t,
                by_assignment[aid],
                active[uid],
                submissions[uid],
                ids,
                origin,
                staged_at,
                snapshot,
            )
    return outcomes


def _reconcile(
    stage_dir: Path,
    snapshot_dir: Path,
    origin: str,
    courses: dict[str, str],
    *,
    require_all_files: bool = False,
) -> tuple[Row, Row]:
    """Read completed local packets. The second return value is private receipt data."""
    stage, source = Evidence(stage_dir), Evidence(snapshot_dir)
    staged_at, targets = _stage(stage, courses)
    by_course = _group(targets, "course")
    snapshot = Snapshot.from_receipt(source, courses, set(by_course), origin)
    if (snapshot.started or snapshot.finished) < staged_at:
        outcomes = {t["key"]: "OBSERVATION_BEFORE_STAGE" for t in targets}
    else:
        outcomes = {}
        for course, batch in by_course.items():
            outcomes.update(
                _read_course(
                    snapshot, course, courses[course], batch, origin, staged_at
                )
            )
    if require_all_files and source.unavailable:
        raise InvalidPacket("Required snapshot evidence is unavailable for audit.")
    counts = Counter(outcomes.values())
    verified = counts[POSTED]
    status = (
        "NO_TARGETS"
        if not targets
        else (POSTED if len(targets) == verified else "RECONCILE")
    )
    summary = {
        "status": status,
        "targets": len(targets),
        "verified_posted": verified,
        "state_counts": dict(counts),
    }
    private = {
        "schema_version": 1,
        "scope": "formative_full_credit_posting_readback",
        "summary": summary,
        "origin": origin,
        "courses": courses,
        "stage_files_sha256": stage.hashes,
        "snapshot_files_sha256": source.hashes,
        "staged_at": staged_at.isoformat(),
        "canvas_readback_at": snapshot.finished.isoformat(),
        "members": [
            {
                "key": t["key"],
                "evidence_digest": t["evidence_digest"],
                "state": outcomes[t["key"]],
            }
            for t in targets
        ],
    }
    return summary, private


def _audit_receipt(path: Path, replay: Row) -> bool:
    """Verify the Store identity and compare the entire regenerated receipt."""
    name = re.fullmatch(r"receipt-([0-9a-f]{64})\.json", path.name)
    if name is None:
        raise InvalidPacket("Invalid receipt filename.")
    if not all(
        hasattr(os, flag) for flag in ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK")
    ):
        raise InvalidPacket("Safe local receipt reading is unavailable.")
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:

        def open_receipt(filename: str, flags: int) -> int:
            return os.open(
                filename, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )

        with open(path.name, "rb", opener=open_receipt) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise InvalidPacket("A regular receipt file is required.")
            saved = json.load(
                stream,
                object_pairs_hook=_unique_fields,
                parse_constant=_reject_constant,
            )
    finally:
        os.close(directory)
    if (
        not isinstance(saved, dict)
        or saved.keys() != replay.keys()
        or any(type(saved[k]) is not type(v) for k, v in replay.items())
        or saved["scope"] != replay["scope"]
        or saved["schema_version"] != replay["schema_version"]
    ):
        raise InvalidPacket("Unsupported posting receipt format.")
    if digest(saved) != name[1]:
        raise InvalidPacket("Receipt content and filename disagree.")
    return digest(replay) == name[1]


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse's default diagnostic echoes invalid (potentially private) arguments.
        raise InvalidPacket("Invalid command arguments. See --help.")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description=__doc__)
    parser.add_argument(
        "--stage", required=True, type=Path, help="Verified staging directory"
    )
    parser.add_argument(
        "--snapshot",
        required=True,
        type=Path,
        help="Completed archive or targeted GET directory",
    )
    parser.add_argument("--origin", required=True, help="Trusted HTTPS Canvas origin")
    parser.add_argument(
        "--course",
        required=True,
        action="append",
        metavar="LABEL=ID",
        help="Trusted course binding (repeatable)",
    )
    receipts = parser.add_mutually_exclusive_group()
    receipts.add_argument(
        "--out",
        type=Path,
        help="Existing owner-only directory for an immutable private receipt",
    )
    receipts.add_argument(
        "--audit-receipt",
        type=Path,
        help="Compare a saved private receipt with a read-only replay",
    )
    try:
        args = parser.parse_args(argv)
        summary, private = _reconcile(
            args.stage,
            args.snapshot,
            _origin(args.origin),
            _courses(args.course),
            require_all_files=args.audit_receipt is not None,
        )
        if args.audit_receipt is not None:
            matched = _audit_receipt(args.audit_receipt, private)
            status = "RECEIPT_MATCH" if matched else "RECEIPT_MISMATCH"
            print(json.dumps({"status": status, "posting": summary}, sort_keys=True))
            return 0 if matched else 1
        if args.out is not None:
            out = args.out
            if (
                not hasattr(os, "geteuid")
                or out.is_symlink()
                or not out.is_dir()
                or out.stat().st_uid != os.geteuid()
                or out.stat().st_mode & 0o777 != 0o700
            ):
                raise InvalidPacket(
                    "An existing owner-writable mode-0700 receipt directory is required."
                )
            Store(out).save("receipt", private)
        print(json.dumps(summary, sort_keys=True))
        return int(summary["status"] == "RECONCILE")
    except (ValueError, OSError, GradebookError, RecursionError) as exc:
        reason = (
            str(exc)
            if isinstance(exc, InvalidPacket)
            else "Local evidence or receipt unavailable."
        )
        print(json.dumps({"status": "INVALID_INPUT", "reason": reason}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
