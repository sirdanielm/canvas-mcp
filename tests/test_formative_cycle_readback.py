"""Fictional accepted private collector artifacts; no client, network or student work."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self
from zipfile import ZipFile

import pytest

from canvas_mcp.gradebook import formative_cycle_readback as reader
from canvas_mcp.gradebook.model import normalize_snapshot, summary

pytestmark = pytest.mark.skipif(
    os.name != "posix",
    reason="The private Canvas collector requires POSIX owner permissions.",
)

CYCLE = "2026-12-12-AM"
TERM = "FALL_2026"
NOW = datetime.fromisoformat("2026-12-12T08:07:00Z")
CAPTURE = "20261212T080500Z"
MIRROR = "20261212T080450Z-baadcafe"
ORIGIN = "https://campus.example.invalid"


def save(path: Path, value: Any) -> str:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = value if isinstance(value, bytes) else json.dumps(value).encode()
    path.write_bytes(data)
    path.chmod(0o600)
    return hashlib.sha256(data).hexdigest()


def fixture(
    base: Path, *, prior: bool = False, history: bool = False, wrong_hash: bool = False
) -> tuple[Path, str]:
    base = base.resolve()
    root = base / "local_gradebooks"
    source = root / "canvas_archive/captures" / CAPTURE
    content = root / "course_mirror" / MIRROR
    library = root / "canvas-library"
    update = library / "updates" / CAPTURE
    claim: dict[str, Any] = {
        "schema": "CANVAS_FORMATIVE_WINDOW_V1",
        "cycle_id": CYCLE,
        "semester": TERM,
        "origin": ORIGIN,
        "local_gradebooks": str(root),
        "delta_root": str(base / "delta"),
        "zip_root": str(base / "zip"),
        "requested_at": "2026-12-12T08:04:02Z",
        "attempt": 1,
        "capture_id": CAPTURE,
        "opens_at": "2026-08-10T00:00:00Z",
        "closes_at": "2026-12-20T00:00:00Z",
        "pointer_sha256": save(
            root / "canvas_archive/LATEST.txt", f"{source}\n".encode()
        ),
        "courses": {},
    }
    manifest: dict[str, Any] = {
        "capture_id": CAPTURE,
        "content_snapshot": str(content),
        "canvas_writes": 0,
        "sheet_writes": 0,
        "grading_calls": 0,
        "holds": [],
        "courses": {},
        "started_at": "2026-12-12T08:05:00Z",
        "finished_at": "2026-12-12T08:06:00Z",
        "status": "COMPLETE_CANVAS_SCOPE_PROVIDER_SEPARATE",
        "attachments": {"SAVED": 1, "REUSED": 2},
        "unique_attachment_versions": 3,
        "new_bytes": 3,
    }
    proof = {
        k: manifest[k]
        for k in (
            "capture_id",
            "content_snapshot",
            "canvas_writes",
            "sheet_writes",
            "new_bytes",
        )
    }
    proof.update(
        status="VERIFIED",
        assignment_endpoint_scope_complete=True,
        coverage_hold_count=0,
        attachment_outcomes=manifest["attachments"],
        history_gaps=int(history),
    )
    courses = {"core": "51", "advanced": "52"}
    checks: dict[str, Any] = {"courses": {}, "canvas_writes": 0, "sheet_writes": 0}
    rows = []
    pins = {}
    mapping = {
        "capture_id": CAPTURE,
        "attachment_locator_states": manifest["attachments"],
        "bundles": [
            {"source_root": str(source), "archive_path": "submission-capture"},
            {"source_root": str(content), "archive_path": "course-mirror"},
        ],
    }
    pins["root-map.json"] = save(update / "root-map.json", mapping)
    pins["course-mirror/manifest.json"] = save(
        update / "course-mirror/manifest.json",
        {"origin": ORIGIN, "id": MIRROR, "courses": courses, "status": "COMPLETE"},
    )
    for label, cid in courses.items():
        directory = source / label
        course = {"id": cid, "workflow_state": "available", "enrollment_term_id": 11}
        enrollments = [
            {
                "type": "StudentEnrollment",
                "user_id": 823,
                "user": {"id": 823, "name": "Fictional Private"},
                "enrollment_state": "active",
            }
        ]
        assignments = [
            {"id": "71", "course_id": cid, "published": True, "grading_type": "points"}
        ]
        submissions: list[dict[str, Any]] = [
            {
                "id": 701,
                "user_id": 823,
                "assignment_id": 71,
                "attempt": 1,
                "submission_type": "online_upload",
                "submitted_at": "2026-12-12T07:09:00Z",
                "score": 0,
                "attachments": [],
            }
        ]
        save(directory / "course-verified.json", course)
        save(directory / "sections.json", [])
        save(directory / "active-enrollments-verified.private.json", enrollments)

        pins[f"submission-capture/{label}/assignments.json"] = save(
            directory / "assignments.json", assignments
        )
        rel = f"course-mirror/{label}/objects/assignments.json"
        pins[rel] = save(update / rel, assignments)
        snapshot = normalize_snapshot(
            ORIGIN, course, [], enrollments, assignments, submissions
        )
        snapshot["fetched_at"] = "2026-12-12T08:06:10Z"
        checks["courses"][label] = summary(snapshot)
        manifest["courses"][label] = {
            "assignments": 1,
            "submission_endpoints_saved": 1,
            "submission_records": 1,
            "versions": 1,
            "history_incomplete": int(history and label == "core"),
            "provider_history_notes": 1,
        }
        binding = {
            "course": label,
            "course_id": cid,
            "assignment_id": "71",
            "user_id": "823",
            "attempt": 1,
            "source_version": "c" * 64,
        }
        files = []
        for fid in ["1", "2"] if label == "core" else ["3"]:
            payload = (fid * 3).encode()
            loc: dict[str, Any] = {
                "bytes": 3,
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
            if fid == "3":
                path = base / "zip" / "old.zip"
                path.parent.mkdir(mode=0o700)
                with ZipFile(path, "w") as archive:
                    archive.writestr("fake", payload)
                path.chmod(0o600)
                loc.update(
                    kind="ZIP_MEMBER", archive_path=str(path), member_path="fake"
                )
            else:
                path = source / "files/fresh" if fid == "1" else base / "delta/old"
                if prior and fid == "2":
                    path = source.parent / "20261211T201000Z/files/old"
                    loc["kind"] = "LOCAL_FILE"
                save(path, payload)
                loc["path"] = str(path)
            payload_sha = "a" * 64 if wrong_hash and fid == "2" else loc["sha256"]
            submissions[0]["attachments"].append(
                {
                    "id": int(fid),
                    "display_name": f"example:{fid}.pdf",
                    "size": 3,
                    "uuid": "faked",
                    "content-type": "application/pdf",
                    "updated_at": "2026-12-12T02:08:00-05:00",
                    "sha256": payload_sha,
                }
            )
            metadata = {
                "file_id": fid,
                "size": 3,
                "native_suffix_sha256": hashlib.sha256(
                    f"example_{fid}.pdf".encode()
                ).hexdigest(),
                "metadata_observations": [
                    {
                        "uuid": "faked",
                        "content_type": "application/pdf",
                        "updated_at": "2026-12-12T07:08:00+00:00",
                        "server_checksums": {"sha256": payload_sha},
                    }
                ],
            }
            rows.append(
                {
                    "state": "SAVED" if fid == "1" else "REUSED",
                    "file_id": fid,
                    "source_signature": reader._signature(metadata),
                    "associations": [binding],
                    "locator": loc,
                }
            )
            files.append(metadata)
        save(directory / "submissions/71.private.json", submissions)
        versions = [
            {
                "current_source_version": "c" * 64,
                "versions": [
                    {
                        **binding,
                        "submission_id": 701,
                        "submission_type": "online_upload",
                        "submitted_at": "2026-12-12T07:09:00+00:00",
                        "attachments": files,
                    }
                ],
            }
        ]
        claim["courses"][label] = {
            "course_id": cid,
            "term_id": "11",
            "gradebook_sha256": save(
                directory / "gradebook-verified.private.json", snapshot
            ),
            "versions_sha256": save(
                directory / "normalized-versions.private.json", versions
            ),
        }
    save(source / "GRADEBOOK-VERIFICATION.safe.json", checks)
    for name, data in (
        ("ARCHIVE-READBACK.safe.json", proof),
        ("manifest.safe.json", manifest),
        ("attachment-index.private.json", rows),
    ):
        pins[f"submission-capture/{name}"] = save(source / name, data)
    claim["intake_sha256"] = save(
        library / "index/intake" / f"{CAPTURE}.json",
        {
            "contract": "CANVAS_SUBMISSION_LIBRARY_INTAKE_V1",
            "capture_id": CAPTURE,
            "content_capture_id": MIRROR,
            "files": pins,
        },
    )
    path = base / "claim.json"
    return path, save(path, claim)


def test_stat_failure_closes_private_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, _ = fixture(tmp_path)
    streams: list[Any] = []
    fdopen = os.fdopen

    def remember(*args: Any, **kwargs: Any) -> Any:
        stream = fdopen(*args, **kwargs)
        streams.append(stream)
        return stream

    def fail_stat(fd: int) -> None:
        raise OSError("simulated inspection failure")

    # Isolate the failure from pytest's own file descriptors and capture streams.
    probe = SimpleNamespace(**vars(os))
    probe.fdopen = remember
    probe.fstat = fail_stat
    monkeypatch.setattr(reader, "os", probe)
    with pytest.raises(OSError, match="simulated inspection failure"):
        reader.read(path)
    assert len(streams) == 1 and streams[0].closed


def test_replay(tmp_path: Path) -> None:
    args = fixture(tmp_path)
    result = reader.project(*args, CYCLE, TERM, now=NOW)
    assert [r["status"] for r in result["receipts"]] == ["VERIFIED"] * 4
    assert reader.project(*args, CYCLE, TERM, now=NOW) == result
    assert result["native_library"] == "UNVERIFIED"
    assert result["private_canvas_archive"]["CORE"] == {
        "new": 1,
        "reused": 1,
        "unverified": 0,
        "history_gaps": 0,
        "provider_notes": 1,
    }
    assert result["receipts"][1]["upstream_id"] == result["receipts"][0]["receipt_id"]


def cli(path: Path, pin: str) -> list[str]:
    return [
        "--cycle-id",
        CYCLE,
        "--semester",
        TERM,
        "--claim",
        str(path),
        "--claim-sha256",
        pin,
    ]


@pytest.fixture(autouse=True)
def freeze_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Self:
            return cls.fromtimestamp(NOW.timestamp(), tz)

    monkeypatch.setattr(reader, "datetime", Clock)


def test_cli_replay_read_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = cli(*fixture(tmp_path))

    def inventory() -> dict[Path, int]:
        return {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}

    before = inventory()
    assert reader.main(argv) == 0
    first = capsys.readouterr().out
    assert reader.main(argv) == 0 and capsys.readouterr().out == first
    assert inventory() == before
    assert all(
        s not in first
        for s in ("Fictional Private", ORIGIN, str(tmp_path), CAPTURE, TERM, "823:71")
    )
    assert all(
        r["verified_at_utc"] == "2026-12-12T08:07:00Z"
        for r in json.loads(first)["receipts"]
    )


@pytest.mark.parametrize(
    "case",
    [
        "stale",
        "wrong_term",
        "pointer",
        "claim",
        "incomplete",
        "expired",
        "future",
        "pin",
        "permissions",
    ],
)
def test_shared_hold(
    tmp_path: Path, case: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path, pin = fixture(tmp_path)
    data = json.loads(path.read_bytes())
    pointer = tmp_path / "local_gradebooks/canvas_archive/LATEST.txt"
    if case == "stale":
        data.update(cycle_id="2026-12-12-PM", requested_at="2026-12-12T20:00:00Z")
    if case == "wrong_term":
        data.update(semester="SPRING_2027")
    if case == "pointer":
        save(pointer, b"another\n")
    if case == "claim":
        data.update(origin="https://different.example.invalid")
    if case == "incomplete":
        data["courses"].pop("advanced")
    if case == "expired":
        data.update(closes_at="2026-12-11T20:00:00Z")
    if case == "future":
        data.update(requested_at="2026-12-12T08:20:00Z")
    pin = save(path, data)
    if case == "pin":
        pin = "0" * 64
    if case == "permissions":
        path.chmod(0o644)
    args = cli(path, pin)
    if case == "stale":
        args[1] = data["cycle_id"]
    assert reader.main(args) == 2
    out = capsys.readouterr()
    assert (
        not out.err
        and json.loads(out.out)["receipts"] == []
        and str(path) not in out.out
    )


@pytest.mark.parametrize(
    "case",
    [
        "zip",
        "changed",
        "missing",
        "symlink",
        "stale_attempt",
        "wrong_source",
        "metadata",
    ],
)
def test_isolate_bad_original(tmp_path: Path, case: str) -> None:
    path, pin = fixture(tmp_path)
    old = tmp_path / "delta/old"
    source = tmp_path / "local_gradebooks/canvas_archive/captures" / CAPTURE / "core"
    if case == "zip":
        with ZipFile(tmp_path / "zip/old.zip", "w") as archive:
            archive.writestr("fake", b"444")
    elif case == "changed":
        old.write_bytes(b"abc")
    elif case == "symlink":
        old.rename(tmp_path / "outside")
        old.symlink_to(tmp_path / "outside")
    elif case == "missing":
        old.rename(tmp_path / "moved")
    else:
        v = source / "normalized-versions.private.json"
        rows = json.loads(v.read_bytes())
        item = rows[0]["versions"][0]
        if case == "stale_attempt":
            item["attempt"] = 2
        if case == "wrong_source":
            item["source_version"] = "f" * 64
            rows[0]["current_source_version"] = "f" * 64
        if case == "metadata":
            item["attachments"][0]["metadata_observations"][0]["uuid"] = "changed"
        claim = json.loads(path.read_bytes())
        claim["courses"]["core"]["versions_sha256"] = save(v, rows)
        pin = save(path, claim)
    result = reader.project(path, pin, CYCLE, TERM, now=NOW)
    held = [r for r in result["receipts"] if r["status"] == "HELD"]
    assert len(held) == 1 and held[0]["stage"] == "ARCHIVE"
    assert held[0]["verified_at_utc"] is None and held[0]["receipt_id"] is None
    assert held[0]["scope"] == ("ADVANCED" if case == "zip" else "CORE")
    if case in {"missing", "symlink", "changed"}:
        assert held[0]["count"] == 1 and held[0]["total"] == 2
        assert result["private_canvas_archive"]["CORE"]["unverified"] == 1


@pytest.mark.parametrize(
    "case", ["term", "gradebook", "missing_endpoint", "score", "roster"]
)
def test_course_hold(tmp_path: Path, case: str) -> None:
    args = fixture(tmp_path)
    folder = tmp_path / "local_gradebooks/canvas_archive/captures" / CAPTURE / "core"
    if case == "gradebook":
        save(folder / "gradebook-verified.private.json", {})
    if case == "term":
        save(
            folder / "course-verified.json",
            {"id": "51", "workflow_state": "available", "enrollment_term_id": 12},
        )
    if case == "missing_endpoint":
        (folder / "submissions/71.private.json").rename(folder / "old")
    if case == "score":
        save(
            folder / "submissions/71.private.json",
            [{"user_id": 823, "assignment_id": 71, "attempt": 1, "score": 20}],
        )
    if case == "roster":
        save(folder / "active-enrollments-verified.private.json", [])
    result = reader.project(*args, CYCLE, TERM, now=NOW)
    assert [r["status"] for r in result["receipts"]] == [
        "HELD",
        "HELD",
        "VERIFIED",
        "VERIFIED",
    ]


def replace_current(base: Path, updates: dict[str, Any]) -> None:
    current = base / "local_gradebooks/canvas_archive/captures" / CAPTURE
    path = current / "core/submissions/71.private.json"
    rows = json.loads(path.read_bytes())
    rows[0]["attachments"][0].update(updates)
    save(path, rows)


@pytest.mark.parametrize(
    "updates",
    [
        {"uuid": "replaced"},
        {"updated_at": "2026-12-12T08:03:00Z"},
        {"display_name": "other.pdf"},
        {"sha256": "a" * 64},
        {"content-type": "image/png"},
    ],
)
def test_same_size_replacement_holds_only_affected_archive(
    tmp_path: Path, updates: dict[str, Any]
) -> None:
    args = fixture(tmp_path)
    before = reader.project(*args, CYCLE, TERM, now=NOW)
    replace_current(tmp_path, updates)
    after = reader.project(*args, CYCLE, TERM, now=NOW)
    for i in (0, 2, 3):
        assert after["receipts"][i] == before["receipts"][i]
    held = after["receipts"][1]
    assert held["status"] == "HELD" and held["reason"] == "ARCHIVE_INDEX_OR_VERSION"
    assert held["receipt_id"] is None and held["verified_at_utc"] is None
    assert after["private_canvas_archive"]["CORE"] is None
    assert reader.project(*args, CYCLE, TERM, now=NOW) == after


def test_replay_ignores_url_rotation_and_equivalent_timestamp(tmp_path: Path) -> None:
    args = fixture(tmp_path)
    before = reader.project(*args, CYCLE, TERM, now=NOW)
    replace_current(tmp_path, {"updated_at": "2026-12-12T07:08:00Z", "url": "rotated"})
    assert reader.project(*args, CYCLE, TERM, now=NOW) == before


def test_matching_server_checksums_must_also_match_reused_bytes(tmp_path: Path) -> None:
    args = fixture(tmp_path, wrong_hash=True)
    result = reader.project(*args, CYCLE, TERM, now=NOW)
    assert [r["reason"] for r in result["receipts"]] == [
        None,
        "ARCHIVE_INDEX_OR_VERSION",
        None,
        None,
    ]


@pytest.mark.parametrize("algorithm", ["md5", "sha1"])
@pytest.mark.parametrize(
    ("label", "attachment", "held"),
    [("core", 0, 1), ("core", 1, 1), ("advanced", 0, 3)],
)
def test_provider_checksum_must_match_bytes_even_without_provider_sha256(
    tmp_path: Path, algorithm: str, label: str, attachment: int, held: int
) -> None:
    path, _ = fixture(tmp_path)
    claim = json.loads(path.read_bytes())
    directory = tmp_path / "local_gradebooks/canvas_archive/captures" / CAPTURE / label
    raw = directory / "submissions/71.private.json"
    normalized = directory / "normalized-versions.private.json"
    submissions = json.loads(raw.read_bytes())
    versions = json.loads(normalized.read_bytes())
    current = submissions[0]["attachments"][attachment]
    observed = versions[0]["versions"][0]["attachments"][attachment]
    del current["sha256"]
    # Keep the native signature, size, local bytes and their SHA-256 unchanged.
    for data, mismatch in (((str(current["id"]) * 3).encode(), False), (b"new", True)):
        checksum = hashlib.new(algorithm, data, usedforsecurity=False).hexdigest()
        current[algorithm] = checksum.upper()
        observed["metadata_observations"][0]["server_checksums"] = {algorithm: checksum}
        save(raw, submissions)
        claim["courses"][label]["versions_sha256"] = save(normalized, versions)
        result = reader.project(path, save(path, claim), CYCLE, TERM, now=NOW)
        for i, receipt in enumerate(result["receipts"]):
            if mismatch and i == held:
                assert receipt["status"] == "HELD"
                assert receipt["reason"] == "ARCHIVE_BYTES_UNVERIFIED"
                assert receipt["receipt_id"] is None
            else:
                assert receipt["status"] == "VERIFIED"


def test_every_digest_must_match_including_the_indexed_sha256() -> None:
    payload = b"x" * (1024 * 1024 + 5)
    expected = {
        name: hashlib.new(name, payload, usedforsecurity=False).hexdigest()
        for name in ("md5", "sha1", "sha256")
    }
    reader._verify_stream(BytesIO(payload), len(payload), expected)
    for name, value in expected.items():
        with pytest.raises(ValueError):
            reader._verify_stream(
                BytesIO(payload), len(payload), {**expected, name: "0" * len(value)}
            )


def test_unsubmitted_without_upload_stays_bound() -> None:
    saved: dict[str, Any] = {
        "submission_id": None,
        "attempt": None,
        "submission_type": "none",
        "submitted_at": None,
        "attachments": [],
    }
    reader._check_current_submission({"attempt": None}, saved)
    with pytest.raises(ValueError):
        reader._check_current_submission({"attachments": {}}, saved)


@pytest.mark.parametrize("updates", [{"id": 702}, {"submission_type": "online_url"}])
def test_current_submission_binding_changes_without_new_attempt(
    tmp_path: Path, updates: dict[str, Any]
) -> None:
    args = fixture(tmp_path)
    folder = tmp_path / "local_gradebooks/canvas_archive/captures" / CAPTURE
    path = folder / "core/submissions/71.private.json"
    rows = json.loads(path.read_bytes())
    rows[0].update(updates)
    save(path, rows)
    result = reader.project(*args, CYCLE, TERM, now=NOW)
    assert [r["status"] for r in result["receipts"]] == [
        "VERIFIED",
        "HELD",
        "VERIFIED",
        "VERIFIED",
    ]


def test_coalesced_history_must_match_one_complete_observation() -> None:
    raw = {
        "display_name": "practice.pdf",
        "size": 3,
        "uuid": "A",
        "content-type": "application/pdf",
    }
    saved = {
        "size": 3,
        "native_suffix_sha256": hashlib.sha256(b"practice.pdf").hexdigest(),
        "metadata_observations": [
            {"uuid": "A", "content_type": "image/png"},
            {"uuid": "B", "content_type": "application/pdf"},
        ],
    }
    with pytest.raises(ValueError):
        reader._check_current_file(raw, saved)
    reader._check_current_file({**raw, "uuid": "B"}, saved)


def test_pointer_race(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    args = fixture(tmp_path)
    original = reader._archive

    def changed(*values: Any) -> dict[str, Any]:
        result = original(*values)
        save(tmp_path / "local_gradebooks/canvas_archive/LATEST.txt", b"changed\n")
        return result

    monkeypatch.setattr(reader, "_archive", changed)
    with pytest.raises(ValueError):
        reader.project(*args, CYCLE, TERM, now=NOW)


@pytest.mark.parametrize(
    ("utc", "expected"),
    [
        ("2026-03-08T06:59:59Z", "2026-03-07-PM"),
        ("2026-03-08T07:00:00Z", "2026-03-08-AM"),
        ("2026-11-01T05:01:00Z", "2026-10-31-PM"),
        ("2026-11-01T06:01:00Z", "2026-10-31-PM"),
        ("2026-12-12T20:00:00Z", "2026-12-12-PM"),
    ],
)
def test_eastern_slots(utc: str, expected: str) -> None:
    assert reader.slot(reader.instant(utc)) == expected


def test_older_capture_payload_allowed_only_for_current_index(tmp_path: Path) -> None:
    args = fixture(tmp_path, prior=True)
    reported = reader.project(*args, CYCLE, TERM, now=NOW)
    assert reported["private_canvas_archive"]["CORE"]["reused"] == 1
    assert reported["receipts"][1]["status"] == "VERIFIED"
    save(
        tmp_path
        / "local_gradebooks/canvas_archive/captures/20261211T201000Z/files/old",
        b"New",
    )
    held = reader.project(*args, CYCLE, TERM, now=NOW)
    assert held["receipts"][1]["status"] == "HELD"
    assert held["receipts"][0] == reported["receipts"][0]


def test_nonprovider_history_holds_archive_not_gradebook(tmp_path: Path) -> None:
    reported = reader.project(*fixture(tmp_path, history=True), CYCLE, TERM, now=NOW)
    assert [r["reason"] for r in reported["receipts"]] == [
        None,
        "CANVAS_HISTORY_GAP",
        None,
        None,
    ]


if __name__ == "__main__":
    # Cross-repo rehearsal: materialize only aggregate JSON on stdout.
    from argparse import ArgumentParser
    from tempfile import TemporaryDirectory

    parser = ArgumentParser()
    parser.add_argument(
        "--case",
        choices=("complete", "core-replaced", "advanced-missing"),
        default="complete",
    )
    scenario = parser.parse_args().case
    with TemporaryDirectory() as scratch:
        base = Path(scratch)
        inputs = fixture(base)
        if scenario == "core-replaced":
            replace_current(base, {"uuid": "replaced"})
        elif scenario == "advanced-missing":
            (base / "zip/old.zip").rename(base / "zip/withheld.zip")
        print(json.dumps(reader.project(*inputs, CYCLE, TERM, now=NOW)))
