"""Fictional Canvas evidence only; never accesses a real archive or model."""

from __future__ import annotations

import copy
import json
import os
import struct
import subprocess
import sys
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from canvas_mcp.gradebook import canvas_masked_archive_eligibility as eligibility
from canvas_mcp.gradebook.canvas_masked_archive_eligibility import (
    CAPTURE,
    CLAIM,
    MASK_SCOPE,
    REVIEW,
    MaskHold,
    canonical,
    current_binding,
    digest,
    png_geometry,
    qualify,
)

requires_posix = pytest.mark.skipif(
    os.name != "posix", reason="Private archive access requires POSIX owner checks."
)


def test_non_posix_private_files_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.name == "posix":
        monkeypatch.setattr(eligibility, "os", SimpleNamespace(name="nt"))
    with pytest.raises(MaskHold, match="UNSUPPORTED_PRIVATE_FILESYSTEM"):
        eligibility.read_private(tmp_path / "unavailable", 10)


def chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload))
    )


def png(pixel: bytes, extra: bytes = b"", tail: bytes = b"") -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + extra
        + chunk(b"IDAT", zlib.compress(b"\x00" + pixel) + tail)
        + chunk(b"IEND", b"")
    )


def utc_string(x: datetime) -> str:
    return x.strftime("%Y-%m-%dT%H:%M:%SZ")


def save(path: Path, data: bytes) -> str:
    path.write_bytes(data)
    path.chmod(0o600)
    return digest(data)


class Fixture:
    def __init__(self, p: Path):
        self.root = p.resolve()
        self.root.chmod(0o700)
        for name in ("originals", "clones", "scopes", "reviews"):
            (self.root / name).mkdir(mode=0o700)
        self.now = datetime.now(UTC)
        self.raw = png(
            b"\x80\xff\x22", chunk(b"tEXt", b"Comment\x00FICTIONAL-IDENTIFIER")
        )
        self.clean = png(b"\x80\x00\x22")
        self.source = {
            "id": "555",
            "sha256": digest(self.raw),
            "signature": "b" * 64,
            "bytes": len(self.raw),
            "mime": "image/png",
        }
        self.current = {
            "schema": CAPTURE,
            "observed_at": (self.now - timedelta(minutes=1)).isoformat(),
            **dict.fromkeys(("submitted", "active", "visible", "published"), True),
            **dict.fromkeys(("excused", "protected", "edpuzzle"), False),
            "kind": "formative",
            "submission_type": "online_upload",
            "origin_scope": "1" * 64,
            "course_id": "234",
            "assignment_id": "56",
            "user_id": "999",
            "submission_id": "10",
            "attempt": "2",
            "source_version": "2" * 64,
            "files": [self.source],
        }
        expected, _ = current_binding(self.current, self.now)
        self.binding = digest(canonical(expected))
        self.attachment = {
            "id": "555",
            "original": "a" * 32 + ".bin",
            "clone": "b" * 32 + ".png",
            "scope": "c" * 32 + ".bin",
            "review": "d" * 32 + ".bin",
        }
        self.raw_path = self.root / "originals" / self.attachment["original"]
        self.clone_path = self.root / "clones" / self.attachment["clone"]
        save(self.raw_path, self.raw)
        save(self.clone_path, self.clean)
        fields = {
            "source_lane": "canvas",
            "purpose": "blind_read",
            "target": "astra",
            "original_sha256": self.source["sha256"],
            "profile_sha256": "c" * 64,
            "mask_version": "header-mask-v1",
            "scope_binding_sha256": self.binding,
        }
        self.scope = {
            "schema": MASK_SCOPE,
            **fields,
            "page_count": 1,
            "expires_at_utc": utc_string(self.now + timedelta(hours=1)),
        }
        self.review = {
            "schema": REVIEW,
            **fields,
            "reviewed_at_utc": utc_string(self.now - timedelta(minutes=1)),
            "review_kind": "INDEPENDENT_ALL_PAGE",
            "pages": [
                {
                    "ordinal": 1,
                    "derivative_sha256": digest(self.clean),
                    "width": 1,
                    "height": 1,
                    "assessment": "VERIFIED_MASK_AND_CONTENT",
                    "header_clear": True,
                    "body_clear": True,
                    "flattened": True,
                }
            ],
        }
        self.reseal()
        self.claim = {
            "schema": CLAIM,
            "attempt_binding_sha256": self.binding,
            "attachments": [self.attachment],
        }

    def reseal(self):
        self.attachment["scope_sha256"] = save(
            self.root / "scopes" / self.attachment["scope"], canonical(self.scope)
        )
        self.review["scope_sha256"] = self.attachment["scope_sha256"]
        self.attachment["review_sha256"] = save(
            self.root / "reviews" / self.attachment["review"], canonical(self.review)
        )

    def run(self, purpose="blind_read", target="astra"):
        return qualify(self.current, self.claim, self.root, self.now, purpose, target)


@requires_posix
def test_qualifies_separate_verified_pixels_without_emitting_identifiers(tmp_path):
    f = Fixture(tmp_path)
    assert f.run() == {
        "status": "MASKED_CLONES_QUALIFIED",
        "originals_checked": 1,
        "derivatives_checked": 1,
        "purpose": "blind_read",
        "send_authorized": False,
    }
    assert f.raw_path.read_bytes() == f.raw and f.clone_path.read_bytes() == f.clean
    assert b"FICTIONAL-IDENTIFIER" not in f.clone_path.read_bytes()


@pytest.mark.parametrize(
    "field,value",
    [
        ("attempt", "3"),
        ("source_version", "3" * 64),
        ("assignment_id", "999"),
        ("user_id", "123"),
    ],
)
def test_current_attempt_assignment_or_item_changes_hold(tmp_path, field, value):
    f = Fixture(tmp_path)
    f.current[field] = value
    with pytest.raises(MaskHold, match="CANVAS_ARCHIVE_BINDING_CHANGED"):
        f.run()


def test_multi_attachment_set_must_be_fully_bound_reviewed(tmp_path):
    f = Fixture(tmp_path)
    f.current["files"].append({**f.source, "id": "556"})
    both, _ = current_binding(f.current, f.now)
    with pytest.raises(MaskHold, match="CANVAS_ARCHIVE_BINDING_CHANGED"):
        f.run()
    f.claim["attempt_binding_sha256"] = digest(canonical(both))
    with pytest.raises(MaskHold, match="INCOMPLETE_ATTACHMENT_SET"):
        f.run()


@requires_posix
def test_two_exact_current_attachments_and_one_changed_source(tmp_path):
    f = Fixture(tmp_path)
    second = png(b"\x22\x22\x22", chunk(b"tEXt", b"Note\x00FICTION-2"))
    second_clone = png(b"\x22\x00\x22")
    f.current["files"].append(
        {
            **f.source,
            "id": "556",
            "sha256": digest(second),
            "signature": "f" * 64,
            "bytes": len(second),
        }
    )
    both, _ = current_binding(f.current, f.now)
    f.binding = digest(canonical(both))
    f.claim["attempt_binding_sha256"] = f.binding
    f.scope["scope_binding_sha256"] = f.binding
    f.review["scope_binding_sha256"] = f.binding
    f.reseal()
    before = copy.deepcopy(f.attachment)
    scope = {**f.scope, "original_sha256": digest(second)}
    review = copy.deepcopy(f.review)
    review["original_sha256"] = digest(second)
    review["pages"][0]["derivative_sha256"] = digest(second_clone)
    a = {
        "id": "556",
        "original": "e" * 32 + ".bin",
        "clone": "e" * 32 + ".png",
        "scope": "e" * 32 + ".bin",
        "review": "e" * 32 + ".bin",
    }
    second_path = f.root / "originals" / a["original"]
    save(second_path, second)
    save(f.root / "clones" / a["clone"], second_clone)
    a["scope_sha256"] = save(f.root / "scopes" / a["scope"], canonical(scope))
    review["scope_sha256"] = a["scope_sha256"]
    a["review_sha256"] = save(f.root / "reviews" / a["review"], canonical(review))
    f.claim["attachments"] = [a, before]
    assert f.run()["derivatives_checked"] == 2
    save(second_path, second[:-1] + b"X")
    with pytest.raises(MaskHold, match="ORIGINAL_HASH_CHANGED"):
        f.run()


@requires_posix
def test_review_shape_cannot_smuggle_notes_comments_or_canvas_location(tmp_path):
    f = Fixture(tmp_path)
    for key in ("comments", "filename", "url", "body"):
        f.review[key] = "fictional student content"
        f.reseal()
        with pytest.raises(MaskHold, match="RECORD_SHAPE_HELD"):
            f.run()
        del f.review[key]


@pytest.mark.parametrize(
    "flag",
    ["active", "visible", "published", "submitted", "protected", "excused", "edpuzzle"],
)
def test_unsafe_canvas_scope_not_qualified(tmp_path, flag):
    f = Fixture(tmp_path)
    f.current[flag] = not f.current[flag]
    f.raw_path.unlink()
    with pytest.raises(MaskHold, match="CANVAS_SCOPE_HELD"):
        f.run()


@pytest.mark.parametrize(
    "mime",
    [
        "application/pdf",
        "application/vnd.google-apps.document",
        "text/html",
        "application/octet-stream",
    ],
)
def test_unsupported_source_stays_in_private_quarantine(tmp_path, mime):
    f = Fixture(tmp_path)
    f.source["mime"] = mime
    with pytest.raises(MaskHold, match="NON_RASTER_REQUIRES_MANUAL_QUARANTINE"):
        f.run()


@requires_posix
@pytest.mark.parametrize("field", ["header_clear", "body_clear", "flattened"])
def test_full_image_review_all_required(tmp_path, field):
    f = Fixture(tmp_path)
    f.review["pages"][0][field] = False
    f.reseal()
    with pytest.raises(MaskHold, match="INCOMPLETE_MASK_REVIEW"):
        f.run()


def test_opaque_clean_png_has_no_ancillary_metadata_extra_data_or_compression_tail():
    assert png_geometry(png(b"\x01\x02\x03")) == (1, 1)
    for kind in (b"iTXt", b"eXIf", b"tEXt", b"acTL"):
        with pytest.raises(MaskHold, match="CLONE_NOT_FLATTENED_PNG"):
            png_geometry(png(b"\x01\x02\x03", chunk(kind, b"FICTIONAL")))
    for content in (
        png(b"\x01\x02\x03") + b"junk",
        png(b"\x01\x02\x03", tail=b"second-stream"),
    ):
        with pytest.raises(MaskHold, match="CLONE_NOT_FLATTENED_PNG"):
            png_geometry(content)


@requires_posix
def test_exact_review_pins_purpose_time_and_no_symlink_or_hardlink(tmp_path):
    f = Fixture(tmp_path)
    with pytest.raises(MaskHold, match="CANVAS_MASK_SCOPE_CHANGED"):
        f.run(target="gemini")
    f.current["observed_at"] = (f.now - timedelta(minutes=16)).isoformat()
    with pytest.raises(MaskHold, match="FRESH_CANVAS_GET_REQUIRED"):
        f.run()
    f.current["observed_at"] = (f.now - timedelta(minutes=1)).isoformat()
    f.scope["expires_at_utc"] = utc_string(f.now)
    f.reseal()
    with pytest.raises(MaskHold, match="MASK_PROOF_TIME_HELD"):
        f.run()
    f.scope["expires_at_utc"] = utc_string(f.now + timedelta(minutes=1))
    f.reseal()
    f.clone_path.unlink()
    f.clone_path.symlink_to(f.raw_path)
    with pytest.raises(MaskHold, match="PRIVATE_FILE_REQUIRED"):
        f.run()
    f.clone_path.unlink()
    os.link(f.raw_path, f.clone_path)
    with pytest.raises(MaskHold, match="PRIVATE_FILE_REQUIRED"):
        f.run()


@requires_posix
def test_changed_clone_or_reviewer_bytes_denied_and_cli_safe(tmp_path):
    f = Fixture(tmp_path)
    pinned_current = f.root / "current.json"
    pinned_claim = f.root / "claim.json"
    p1 = save(pinned_current, canonical(f.current))
    p2 = save(pinned_claim, canonical(f.claim))
    command = [
        sys.executable,
        "-B",
        "-m",
        "canvas_mcp.gradebook.canvas_masked_archive_eligibility",
        "--current",
        str(pinned_current),
        "--current-sha256",
        p1,
        "--claim",
        str(pinned_claim),
        "--claim-sha256",
        p2,
        "--purpose",
        "blind_read",
        "--target",
        "astra",
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == f.run()
    assert "FICTIONAL" not in result.stdout and str(f.root) not in result.stdout
    save(f.clone_path, png(b"\x22\x33\x44"))
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert (
        result.returncode == 2
        and json.loads(result.stdout)["reason"] == "DERIVATIVE_HASH_CHANGED"
    )
    review = f.root / "reviews" / f.attachment["review"]
    review.write_bytes(review.read_bytes() + b" ")
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert (
        result.returncode == 2
        and json.loads(result.stdout)["reason"] == "OWNER_PIN_MISMATCH"
    )


@requires_posix
def test_raw_animated_or_composite_source_can_never_use_one_page_review(tmp_path):
    f = Fixture(tmp_path)
    for raw in (
        png(b"\x01\x02\x03", chunk(b"acTL", struct.pack(">II", 2, 0))),
        f.raw + png(b"\x01\x02\x03"),
    ):
        f.source.update(sha256=save(f.raw_path, raw), bytes=len(raw))
        current, _ = current_binding(f.current, f.now)
        f.claim["attempt_binding_sha256"] = digest(canonical(current))
        with pytest.raises(MaskHold, match="ORIGINAL_MULTIFRAME_OR_STRUCTURE_HELD"):
            f.run()


@requires_posix
def test_shared_scope_review_lease_limited_to_seven_days(tmp_path):
    f = Fixture(tmp_path)
    f.scope["expires_at_utc"] = utc_string(f.now + timedelta(days=8))
    f.reseal()
    with pytest.raises(MaskHold, match="MASK_PROOF_TIME_HELD"):
        f.run()
