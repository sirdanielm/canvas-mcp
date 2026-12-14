"""Read one pinned private collector capture for a 12HRsdmGrAss cycle.

This is not a collector, a scheduler or an approval route. The operator owns
the cycle pins; neither the path nor the checksums authenticate the operator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any, BinaryIO
from zipfile import BadZipFile, ZipFile
from zlib import error as ZipError
from zoneinfo import ZoneInfo

from .client import GradebookError
from .formative_posting import _origin, _reject_constant, _unique_fields
from .model import digest, identifier, normalize_snapshot, summary

Record = dict[str, Any]
COURSES = ("core", "advanced")
EASTERN = ZoneInfo("America/New_York")
SHA = re.compile(r"[a-f0-9]{64}")
CAPTURE = re.compile(r"[0-9]{8}T[0-9]{6}Z")
INVALID = (
    OSError,
    TypeError,
    ValueError,
    KeyError,
    AttributeError,
    OverflowError,
    RecursionError,
    GradebookError,
)
LIMIT = 128 * 1024 * 1024


def require(ok: object) -> None:
    if not ok:
        raise ValueError("Unverified local receipt")


def instant(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None)
    return stamp.astimezone(UTC)


def slot(stamp: datetime) -> str:
    local = stamp.astimezone(EASTERN)
    # Civil time, including both occurrences of 01:xx on the fall-back date.
    return (local - timedelta(hours=3)).strftime("%Y-%m-%d-") + (
        "AM" if 3 <= local.hour < 15 else "PM"
    )


@contextmanager
def private_file(path: Path) -> Iterator[BinaryIO]:
    require(path.is_absolute() and path.resolve(strict=True) == path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        with os.fdopen(fd, "rb", closefd=False) as stream:
            info = os.fstat(fd)
            if not (
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid()
                and not info.st_mode & 0o077
            ):
                raise ValueError("Private regular file required")
            yield stream
    finally:
        os.close(fd)


def read(path: Path, pin: str | None = None, limit: int = LIMIT) -> bytes:
    with private_file(path) as stream:
        size = os.fstat(stream.fileno()).st_size
        require(0 < size <= limit)
        data = stream.read(size + 1)
    require(
        len(data) == size and (pin is None or hashlib.sha256(data).hexdigest() == pin)
    )
    return data


def document(path: Path, pin: str | None = None) -> Any:
    return json.loads(
        read(path, pin),
        object_pairs_hook=_unique_fields,
        parse_constant=_reject_constant,
    )


def count(value: Any) -> int:
    require(type(value) is int and value >= 0)
    return int(value)


def _accepted(
    claim: Record, cycle: str, semester: str, now: datetime
) -> tuple[Path, Record, Record, Record]:
    """Validate the native intake, pointer and coverage before trusting a course."""
    capture_id = claim["capture_id"]
    require(
        claim["schema"] == "CANVAS_FORMATIVE_WINDOW_V1"
        and claim["cycle_id"] == cycle
        and claim["semester"] == semester
        and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", semester)
        and CAPTURE.fullmatch(capture_id)
        and count(claim["attempt"]) > 0
        and set(claim["courses"]) == set(COURSES)
        and _origin(claim["origin"]) == claim["origin"]
    )
    for key in ("intake_sha256", "pointer_sha256"):
        require(SHA.fullmatch(claim[key]))
    root = Path(claim["local_gradebooks"])
    source = root / "canvas_archive" / "captures" / capture_id
    library = root / "canvas-library"
    update = library / "updates" / capture_id
    pointer = root / "canvas_archive/LATEST.txt"
    require(read(pointer, claim["pointer_sha256"], 4096) == f"{source}\n".encode())
    intake = document(
        library / "index/intake" / f"{capture_id}.json", claim["intake_sha256"]
    )
    pins = intake["files"]
    content_id = intake["content_capture_id"]
    require(
        intake["contract"] == "CANVAS_SUBMISSION_LIBRARY_INTAKE_V1"
        and intake["capture_id"] == capture_id
        and re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}", content_id)
    )
    content = root / "course_mirror" / content_id
    paths = {
        "root-map.json",
        "course-mirror/manifest.json",
        "submission-capture/manifest.safe.json",
        "submission-capture/ARCHIVE-READBACK.safe.json",
        "submission-capture/attachment-index.private.json",
    }
    for label in COURSES:
        paths.update(
            (
                f"course-mirror/{label}/objects/assignments.json",
                f"submission-capture/{label}/assignments.json",
            )
        )
    require(set(pins) == paths and all(SHA.fullmatch(pin) for pin in pins.values()))
    mapping = document(update / "root-map.json", pins["root-map.json"])
    require(
        mapping["capture_id"] == capture_id
        and len(mapping["bundles"]) == 2
        and {r["archive_path"]: r["source_root"] for r in mapping["bundles"]}
        == {"course-mirror": str(content), "submission-capture": str(source)}
    )
    mirror = document(
        update / "course-mirror/manifest.json", pins["course-mirror/manifest.json"]
    )
    courses = {k: identifier(claim["courses"][k]["course_id"]) for k in COURSES}
    require(
        len(set(courses.values())) == 2
        and mirror["courses"] == courses
        and mirror["origin"] == claim["origin"]
        and mirror["status"] == "COMPLETE"
        and mirror["id"] == content_id
    )

    manifest = document(
        source / "manifest.safe.json", pins["submission-capture/manifest.safe.json"]
    )
    proof = document(
        source / "ARCHIVE-READBACK.safe.json",
        pins["submission-capture/ARCHIVE-READBACK.safe.json"],
    )
    for data in (proof, manifest):
        require(
            data["capture_id"] == capture_id
            and data["content_snapshot"] == str(content)
            and count(data["canvas_writes"]) == count(data["sheet_writes"]) == 0
        )
    require(
        proof["status"] == "VERIFIED"
        and proof["assignment_endpoint_scope_complete"] is True
        and count(proof["coverage_hold_count"]) == count(manifest["grading_calls"]) == 0
        and manifest["status"]
        in {"CANVAS_CAPTURE_VERIFIED", "COMPLETE_CANVAS_SCOPE_PROVIDER_SEPARATE"}
        and manifest["holds"] == []
        and set(manifest["courses"]) == set(COURSES)
        and proof["attachment_outcomes"]
        == manifest["attachments"]
        == mapping["attachment_locator_states"]
        and count(proof["new_bytes"]) == count(manifest["new_bytes"])
    )
    requested, start, end = (
        instant(t)
        for t in (
            claim["requested_at"],
            manifest["started_at"],
            manifest["finished_at"],
        )
    )
    require(
        slot(requested) == slot(start) == slot(end) == cycle
        and instant(claim["opens_at"]) <= requested <= start <= end <= now
        and now < instant(claim["closes_at"])
        # The owner allocates a second-precision ID just before GET starts.
        and requested.replace(microsecond=0) <= instant(capture_id) <= start
    )
    return source, manifest, pins, proof


def _grades(
    source: Path,
    claim: Record,
    manifest: Record,
    pins: Record,
    label: str,
    now: datetime,
) -> tuple[set[str], list[Record]]:
    """Rebuild the published graded snapshot from independently reopened GETs."""
    binding = claim["courses"][label]
    cid = identifier(binding["course_id"])
    directory = source / label
    update = source.parents[2] / "canvas-library/updates" / source.name
    course = document(directory / "course-verified.json")
    require(
        identifier(course["id"]) == cid
        and course["workflow_state"] == "available"
        and identifier(course["enrollment_term_id"]) == identifier(binding["term_id"])
    )
    assignments = document(
        directory / "assignments.json",
        pins[f"submission-capture/{label}/assignments.json"],
    )
    relative = f"course-mirror/{label}/objects/assignments.json"
    mirrored = document(update / relative, pins[relative])

    def ids(records: list[Record]) -> set[str]:
        values = {
            identifier(r["id"]) for r in records if identifier(r["course_id"]) == cid
        }
        require(values and len(values) == len(records))
        return values

    aids = ids(assignments)
    scope = manifest["courses"][label]
    require(
        aids == ids(mirrored)
        and len(aids)
        == count(scope["assignments"])
        == count(scope["submission_endpoints_saved"])
    )
    submissions = []
    for aid in sorted(aids):
        rows = document(directory / "submissions" / f"{aid}.private.json")
        require(
            len(
                {
                    identifier(r["user_id"])
                    for r in rows
                    if identifier(r["assignment_id"]) == aid
                }
            )
            == len(rows)
        )
        submissions.extend(rows)
    require(
        len(submissions) == count(scope["submission_records"])
        and SHA.fullmatch(binding["gradebook_sha256"])
    )
    actual = document(
        directory / "gradebook-verified.private.json", binding["gradebook_sha256"]
    )
    fetched = instant(actual["fetched_at"])
    require(
        instant(manifest["finished_at"]) <= fetched <= now
        and slot(fetched) == claim["cycle_id"]
    )
    expected = normalize_snapshot(
        claim["origin"],
        course,
        document(directory / "sections.json"),
        document(directory / "active-enrollments-verified.private.json"),
        assignments,
        submissions,
    )
    expected["fetched_at"] = actual["fetched_at"]
    check = document(source / "GRADEBOOK-VERIFICATION.safe.json")
    require(
        actual["cells"]
        and digest(actual) == digest(expected)
        and count(check["canvas_writes"]) == count(check["sheet_writes"]) == 0
        and summary(expected) == check["courses"][label]
    )
    return aids, submissions


def _verify_stream(stream: IO[bytes], size: int, expected: dict[str, str]) -> None:
    # SHA-256 is mandatory. A provider's legacy checksums can only veto reuse.
    legacy = {
        name: hashlib.new(name, usedforsecurity=False)
        for name in ("md5", "sha1")
        if name in expected
    }
    sha256 = hashlib.sha256()
    remaining = size
    while remaining:
        data = stream.read(min(remaining, 1024 * 1024))
        require(data)
        sha256.update(data)
        for hasher in legacy.values():
            hasher.update(data)
        remaining -= len(data)
    require(stream.read(1) == b"")
    require(sha256.hexdigest() == expected["sha256"])
    require(all(h.hexdigest() == expected[name] for name, h in legacy.items()))


def _check_size(locator: Record) -> int:
    size = count(locator["bytes"])
    require(0 < size <= 512 * 1024 * 1024 and SHA.fullmatch(locator["sha256"]))
    return size


def _verify_standalone(
    row: Record, source: Path, claim: Record, expected: dict[str, str]
) -> None:
    locator = row["locator"]
    size = _check_size(locator)
    require(locator.get("kind") in {None, "LOCAL_FILE", "PRIOR_DELTA_FILE"})
    path = source.parents[3] / locator["path"]
    if row["state"] == "SAVED":
        require(path.is_relative_to(source / "files"))
    elif path.is_relative_to(source.parent):
        parts = path.relative_to(source.parent).parts
        require(
            len(parts) > 2
            and CAPTURE.fullmatch(parts[0])
            and parts[0] <= source.name
            and parts[1] == "files"
        )
    else:
        require(path.is_relative_to(Path(claim["delta_root"])))
    with private_file(path) as stream:
        require(os.fstat(stream.fileno()).st_size == size)
        _verify_stream(stream, size, expected)


def _verify_files(
    rows: list[Record],
    source: Path,
    claim: Record,
    checksums: dict[tuple[str, str], dict[str, str]],
) -> Counter[str]:
    """Hash each ZIP from one open descriptor, without extraction or N open containers."""
    verified: Counter[str] = Counter()
    groups: dict[Path, list[tuple[Record, dict[str, str]]]] = defaultdict(list)
    for row in rows:
        locator = row["locator"]
        expected = checksums[(identifier(row["file_id"]), row["source_signature"])]
        try:
            if locator.get("kind") == "ZIP_MEMBER":
                path = Path(locator["archive_path"])
                require(
                    row["state"] == "REUSED"
                    and path.is_relative_to(Path(claim["zip_root"]))
                )
                groups[path].append((locator, expected))
            else:
                _verify_standalone(row, source, claim, expected)
                verified[row["state"]] += 1
        except INVALID:
            continue
    require(len(groups) <= 128)
    archive_errors = (*INVALID, BadZipFile, RuntimeError, EOFError, ZipError)
    for path, members in groups.items():
        try:
            with private_file(path) as stream, ZipFile(stream) as archive:
                names = Counter(archive.namelist())
                for loc, expected in members:
                    try:
                        size = _check_size(loc)
                        require(names[loc["member_path"]] == 1)
                        info = archive.getinfo(loc["member_path"])
                        require(
                            info.file_size == size
                            and not info.is_dir()
                            and not info.flag_bits & 1
                        )
                        with archive.open(info) as member:
                            _verify_stream(member, size, expected)
                        verified["REUSED"] += 1
                    except archive_errors:
                        continue
        except archive_errors:
            continue
    return verified


def _indexed(source: Path, manifest: Record, pins: Record) -> list[Record]:
    rows: list[Record] = document(
        source / "attachment-index.private.json",
        pins["submission-capture/attachment-index.private.json"],
    )
    outcomes = Counter(row["state"] for row in rows)
    require(
        set(outcomes) <= {"SAVED", "REUSED"}
        and dict(outcomes) == {k: count(v) for k, v in manifest["attachments"].items()}
        and len(rows) == count(manifest["unique_attachment_versions"])
        and sum(
            count(row["locator"]["bytes"]) for row in rows if row["state"] == "SAVED"
        )
        == manifest["new_bytes"]
    )
    seen = set()
    for row in rows:
        key = (identifier(row["file_id"]), row["source_signature"])
        require(
            SHA.fullmatch(key[1])
            and key not in seen
            and row["associations"]
            and all(a["course"] in COURSES for a in row["associations"])
        )
        seen.add(key)
    return rows


def _signature(f: Record) -> str:
    """Existing collector signature (including changed metadata on a reused file ID)."""
    fields = ("uuid", "created_at", "updated_at", "modified_at", "content_type")
    return digest(
        {
            "file_id": f["file_id"],
            "size": count(f["size"]),
            "suffix": f["native_suffix_sha256"],
            "observations": sorted(
                {
                    json.dumps({k: o.get(k) for k in fields}, sort_keys=True)
                    for o in f["metadata_observations"]
                }
            ),
        }
    )


def _check_current_file(raw: Record, saved: Record) -> None:
    """Match the collector's stable fields, independent of signed URL rotation."""
    display = raw["display_name"]
    require(
        isinstance(display, str)
        and display
        and not display.startswith("[CONTENT_REDACTED")
    )
    suffix = re.sub(r'[\x00/\\:*?"<>|]+', "_", display)
    require(
        count(raw["size"]) == count(saved["size"])
        and hashlib.sha256(suffix.encode()).hexdigest() == saved["native_suffix_sha256"]
    )
    observed: Record = {}
    if raw.get("uuid") is not None:
        observed["uuid"] = raw["uuid"]
    for field in ("created_at", "updated_at", "modified_at"):
        if field in raw:
            stamp = raw[field]
            observed[field] = instant(stamp).isoformat() if stamp is not None else None
    mime = raw.get("content-type", raw.get("content_type"))
    if mime is not None:
        observed["content_type"] = mime
    checksums = {
        k: raw[k].lower() for k in ("md5", "sha1", "sha256") if raw.get(k) is not None
    }
    if checksums:
        observed["server_checksums"] = checksums
    # The collector can coalesce history and current observations. Require
    # one complete matching observation, never a mix of fields from several.
    require(observed in saved["metadata_observations"])


def _check_current_submission(raw: Record, saved: Record) -> None:
    submitted = raw.get("submitted_at")
    require(
        raw.get("id") == saved["submission_id"]
        and type(raw.get("id")) is type(saved["submission_id"])
        and raw.get("attempt") == saved["attempt"]
        and type(raw.get("attempt")) is type(saved["attempt"])
        and (raw.get("submission_type") or "none") == saved["submission_type"]
        and (instant(submitted).isoformat() if submitted is not None else None)
        == saved["submitted_at"]
    )
    attachments = raw.get("attachments")
    require(attachments is None or isinstance(attachments, list))
    require(saved["submission_type"] != "online_upload" or attachments)
    files = {identifier(f["file_id"]): f for f in saved["attachments"]}
    require(len(files) == len(saved["attachments"]))
    for current in attachments or []:
        _check_current_file(current, files.pop(identifier(current["id"])))
    require(not files)


def _archive(
    source: Path,
    claim: Record,
    manifest: Record,
    label: str,
    aids: set[str],
    submissions: list[Record],
    rows: list[Record],
) -> Record:
    binding = claim["courses"][label]
    require(SHA.fullmatch(binding["versions_sha256"]))
    normalized = document(
        source / label / "normalized-versions.private.json", binding["versions_sha256"]
    )
    scope = manifest["courses"][label]
    require(
        len(normalized) == scope["submission_records"]
        and sum(len(r["versions"]) for r in normalized) == count(scope["versions"])
    )

    # A previous archive's bytes are reusable. Its old "current" attempt is not.
    latest = {
        (identifier(r["assignment_id"]), identifier(r["user_id"])): r
        for r in submissions
    }
    require(len(latest) == len(submissions))
    for item in normalized:
        current = [
            v
            for v in item["versions"]
            if v["source_version"] == item["current_source_version"]
        ]
        require(
            len(current) == 1
            and identifier(current[0]["course_id"]) == identifier(binding["course_id"])
        )
        row = current[0]
        key = identifier(row["assignment_id"]), identifier(row["user_id"])
        _check_current_submission(latest.pop(key), row)
    require(not latest)

    # Compare the native index with the separate normalized version inventory.
    def identity(a: Record, fid: Any) -> tuple[str, ...]:
        require(
            identifier(a["course_id"]) == identifier(binding["course_id"])
            and identifier(a["assignment_id"]) in aids
            and SHA.fullmatch(a["source_version"])
        )
        return (
            identifier(a["assignment_id"]),
            identifier(a["user_id"]),
            identifier(a["attempt"]),
            a["source_version"],
            identifier(fid),
        )

    # Native signatures omit provider checksums. Combine observations for
    # the same indexed version without allowing one to override another.
    checksums = {
        (identifier(r["file_id"]), r["source_signature"]): {
            "sha256": r["locator"]["sha256"]
        }
        for r in rows
        if any(a["course"] == label for a in r["associations"])
    }

    def checked_signature(f: Record) -> str:
        signature = _signature(f)
        expected = checksums[(identifier(f["file_id"]), signature)]
        for observation in f["metadata_observations"]:
            for name, value in observation.get("server_checksums", {}).items():
                require(name in ("md5", "sha1", "sha256"))
                require(expected.setdefault(name, value) == value)
        return signature

    expected = Counter(
        (identity(v, f["file_id"]), checked_signature(f), count(f["size"]))
        for r in normalized
        for v in r["versions"]
        for f in v["attachments"]
    )
    selected = []
    observed: Counter[tuple[tuple[str, ...], str, int]] = Counter()
    for row in rows:
        links = [a for a in row["associations"] if a["course"] == label]
        if links:
            selected.append(row)
            observed.update(
                (
                    identity(a, row["file_id"]),
                    row["source_signature"],
                    count(row["locator"]["bytes"]),
                )
                for a in links
            )
    require(observed == expected and all(n == 1 for n in expected.values()))
    verified = _verify_files(selected, source, claim, checksums)
    return {
        "new": verified["SAVED"],
        "reused": verified["REUSED"],
        "unverified": len(selected) - sum(verified.values()),
        "history_gaps": count(scope["history_incomplete"]),
        "provider_notes": count(scope["provider_history_notes"])
        if "provider_history_notes" in scope
        else None,
    }


def project(
    path: Path,
    expected_sha: str,
    cycle: str,
    semester: str,
    *,
    now: datetime | None = None,
) -> Record:
    """Read-only projection. A shared-proof failure yields no usable envelopes."""
    began = now or datetime.now(UTC)
    require(SHA.fullmatch(expected_sha))
    claim = document(path, expected_sha)
    source, manifest, pins, proof = _accepted(claim, cycle, semester, began)
    try:
        index = _indexed(source, manifest, pins)
    except INVALID:
        index = None
    receipts = []
    deltas = {}
    for label in COURSES:
        total = count(manifest["courses"][label]["assignments"])
        try:
            aids, submissions = _grades(source, claim, manifest, pins, label, began)
        except INVALID:
            aids, submissions = set(), []
        issues = None
        if index is not None and aids:
            try:
                issues = _archive(
                    source, claim, manifest, label, aids, submissions, index
                )
            except INVALID:
                # Hold only this archive when independent gradebook checks passed.
                issues = None
        deltas[label.upper()] = issues
        upstream = None
        details = [
            (
                "GRADEBOOK",
                len(aids),
                total,
                None if aids else "GRADEBOOK_BINDING_OR_COVERAGE",
            )
        ]
        if issues is None:
            details.append(
                (
                    "ARCHIVE",
                    0,
                    0,
                    "ARCHIVE_INDEX_OR_VERSION" if aids else "GRADEBOOK_REQUIRED",
                )
            )
        else:
            good = issues["new"] + issues["reused"]
            reason = (
                "ARCHIVE_BYTES_UNVERIFIED"
                if issues["unverified"]
                else ("CANVAS_HISTORY_GAP" if issues["history_gaps"] else None)
            )
            details.append(("ARCHIVE", good, good + issues["unverified"], reason))
        for stage, done, expected, reason in details:
            token = (
                digest([expected_sha, stage, label, upstream]) if not reason else None
            )
            receipts.append(
                {
                    "schema": "12HRsdmGrAss.v1",
                    "cycle_id": cycle,
                    "stage": stage,
                    "scope": label.upper(),
                    "attempt": claim["attempt"],
                    "status": "HELD" if reason else "VERIFIED",
                    "receipt_id": token,
                    "upstream_id": upstream,
                    "count": done,
                    "total": expected,
                    "reason": reason,
                    "evidence_at_utc": instant(manifest["finished_at"])
                    .isoformat()
                    .replace("+00:00", "Z"),
                    "verified_at_utc": None,
                }
            )
            upstream = token
    require(
        read(source.parent.parent / "LATEST.txt", claim["pointer_sha256"], 4096)
        == f"{source}\n".encode()
    )
    require(
        count(proof["history_gaps"])
        == sum(count(s["history_incomplete"]) for s in manifest["courses"].values())
    )
    completed = now or datetime.now(UTC)
    require(began <= completed < instant(claim["closes_at"]))
    for receipt in receipts:
        if receipt["status"] == "VERIFIED":
            receipt["verified_at_utc"] = (
                completed.astimezone(UTC).isoformat().replace("+00:00", "Z")
            )
    return {
        "receipts": receipts,
        "private_canvas_archive": deltas,
        "native_library": "UNVERIFIED",
        "provider_originals": "NOT_COVERED",
        "capture_binding": digest([claim["capture_id"], claim["intake_sha256"]]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claim", type=Path, required=True)
    parser.add_argument("--claim-sha256", required=True)
    parser.add_argument("--cycle-id", required=True)
    parser.add_argument("--semester", required=True)
    args = parser.parse_args(argv)
    try:
        result = project(
            args.claim,
            args.claim_sha256,
            args.cycle_id,
            args.semester,
        )
    except INVALID:
        result = {
            "receipts": [],
            "status": "HELD",
            "reason": "ACCEPTED_CYCLE_UNVERIFIED",
            "native_library": "UNVERIFIED",
        }
    print(json.dumps(result, sort_keys=True))
    return (
        0
        if result["receipts"]
        and all(r["status"] == "VERIFIED" for r in result["receipts"])
        else 2
    )


if __name__ == "__main__":
    raise SystemExit(main())
