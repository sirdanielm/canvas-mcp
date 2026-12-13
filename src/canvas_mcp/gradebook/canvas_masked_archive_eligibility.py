"""Canvas originals stay local; qualify only independently reviewed raster clones.

No downloader, OCR service, reviewer, upload, publisher, or credential access.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import stat
import struct
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

CAPTURE = "canvas.mask.current.v1"
CLAIM = "canvas.mask.archive-qualification.v1"
MASK_SCOPE = "grass.mask.scope.v1"
REVIEW = "grass.mask.release.v1"
ID = re.compile(r"[1-9][0-9]{0,19}\Z", re.ASCII)
SHA = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
SHARED_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", re.ASCII
)
BASENAME = re.compile(r"[0-9a-f]{32}\.(?:bin|png)\Z", re.ASCII)
BINDING = (
    "course_id",
    "assignment_id",
    "user_id",
    "submission_id",
    "attempt",
    "source_version",
)
TARGETS = {"blind_read": {"astra", "gemini"}, "cloud_shadow": {"shadow-job"}}
IMMUTABLE_RASTER = {"image/png"}
MAX_METADATA = 1024 * 1024
MAX_IMAGE = 32 * 1024 * 1024
MAX_CLONE = 10 * 1024 * 1024
MAX_CLONE_BUNDLE = 48 * 1024 * 1024
MAX_ATTEMPT_BYTES = 128 * 1024 * 1024
MAX_PIXELS = 16_000_000


class MaskHold(ValueError):
    """Only stable non-sensitive error codes leave the local checker."""


def need(condition: bool, reason: str) -> None:
    if not condition:
        raise MaskHold(reason)


def obj(value: Any, items: set[str]) -> dict[str, Any]:
    need(type(value) is dict and set(value) == items, "RECORD_SHAPE_HELD")
    return value  # type: ignore[no-any-return]


def sha_ok(value: Any) -> bool:
    return type(value) is str and SHA.fullmatch(value) is not None


def matches(value: Any, regex: re.Pattern[str]) -> bool:
    return type(value) is str and regex.fullmatch(value) is not None


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, val in pairs:
        need(key not in result, "DUPLICATE_JSON_KEY")
        result[key] = val
    return result


def read_private(path: Path, maximum: int) -> bytes:
    need(os.name == "posix", "UNSUPPORTED_PRIVATE_FILESYSTEM")
    need(
        path.is_absolute() and path.resolve() == path and not path.is_symlink(),
        "PRIVATE_FILE_REQUIRED",
    )
    parent = path.parent
    d = parent.stat()
    need(
        stat.S_ISDIR(d.st_mode)
        and d.st_uid == os.getuid()
        and stat.S_IMODE(d.st_mode) == 0o700,
        "PRIVATE_DIRECTORY_REQUIRED",
    )
    need(
        not any((x / ".git").exists() for x in (parent, *parent.parents)),
        "GIT_PATH_HELD",
    )
    pfd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        dfd = os.fstat(pfd)
        need(
            (d.st_dev, d.st_ino) == (dfd.st_dev, dfd.st_ino),
            "PRIVATE_DIRECTORY_REQUIRED",
        )
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=pfd)
        with os.fdopen(fd, "rb") as f:
            file = os.fstat(f.fileno())
            need(
                stat.S_ISREG(file.st_mode)
                and file.st_uid == os.getuid()
                and stat.S_IMODE(file.st_mode) == 0o600
                and file.st_nlink == 1,
                "PRIVATE_FILE_REQUIRED",
            )
            need(0 < file.st_size <= maximum, "LOCAL_BYTE_LIMIT")
            data = f.read(maximum + 1)
            need(
                len(data) == file.st_size and file.st_size <= maximum,
                "LOCAL_BYTE_LIMIT",
            )
            return data
    finally:
        os.close(pfd)


def pinned(path: Path, expected: str, maximum: int = MAX_METADATA) -> Any:
    need(sha_ok(expected), "OWNER_PIN_REQUIRED")
    data = read_private(path, maximum)
    need(hmac.compare_digest(digest(data), expected), "OWNER_PIN_MISMATCH")
    return json.loads(data, object_pairs_hook=unique_pairs)


def parse_time(value: Any) -> datetime:
    need(type(value) is str and len(value) <= 40, "INVALID_OBSERVATION_TIME")
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    need(date.utcoffset() is not None, "INVALID_OBSERVATION_TIME")
    return date


def single_png_chunks(data: bytes, reason: str) -> Iterator[tuple[bytes, bytes]]:
    need(data.startswith(b"\x89PNG\r\n\x1a\n"), reason)
    pos = 8
    for n in range(8192):
        need(pos + 12 <= len(data), reason)
        size, kind = struct.unpack_from(">I4s", data, pos)
        finish = pos + 12 + size
        need(finish <= len(data), reason)
        contents = data[pos + 8 : finish - 4]
        need(
            zlib.crc32(kind + contents)
            == struct.unpack_from(">I", data, finish - 4)[0],
            reason,
        )
        need(
            (kind == b"IHDR") == (n == 0) and kind not in (b"acTL", b"fcTL", b"fdAT"),
            reason,
        )
        if kind == b"IEND":
            need(size == 0 and finish == len(data), reason)
            yield kind, contents
            return
        yield kind, contents
        pos = finish
    raise MaskHold(reason)


def png_geometry(data: bytes) -> tuple[int, int]:
    """Strict canonical RGB PNG: reject hidden chunks, trailers or zlib payloads."""
    width, height = 0, 0
    compressed = bytearray()
    for kind, contents in single_png_chunks(data, "CLONE_NOT_FLATTENED_PNG"):
        size = len(contents)
        if kind == b"IHDR":
            need(size == 13, "CLONE_NOT_FLATTENED_PNG")
            width, height, depth, color, codec, filt, interlace = struct.unpack(
                ">IIBBBBB", contents
            )
            need(
                0 < width <= 10000
                and 0 < height <= 10000
                and width * height <= MAX_PIXELS
                and (depth, color, codec, filt, interlace) == (8, 2, 0, 0, 0),
                "CLONE_NOT_FLATTENED_PNG",
            )
        elif kind == b"IDAT":
            need(width > 0 and size > 0, "CLONE_NOT_FLATTENED_PNG")
            compressed.extend(contents)
        elif kind == b"IEND":
            need(bool(compressed), "CLONE_NOT_FLATTENED_PNG")
        else:
            # This deliberately denies EXIF, text/iTXt, ICC, APNG and any other ancillary chunk.
            raise MaskHold("CLONE_NOT_FLATTENED_PNG")
    length = (width * 3 + 1) * height
    reader = zlib.decompressobj()
    pixels = reader.decompress(compressed, length + 1)
    need(
        len(pixels) == length
        and reader.eof
        and not reader.unused_data
        and not reader.unconsumed_tail
        and all(pixels[i] <= 4 for i in range(0, length, width * 3 + 1)),
        "CLONE_NOT_FLATTENED_PNG",
    )
    return width, height


def current_binding(
    capture: Any, now: datetime
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Use independently trusted *current* GET, never infer scope from files."""
    c = obj(
        capture,
        {
            "schema",
            "observed_at",
            "submitted",
            "active",
            "visible",
            "excused",
            "protected",
            "published",
            "edpuzzle",
            "kind",
            "submission_type",
            "origin_scope",
            "files",
            *BINDING,
        },
    )
    need(
        c["schema"] == CAPTURE
        and sha_ok(c["origin_scope"])
        and sha_ok(c["source_version"])
        and all(matches(c[k], ID) for k in BINDING[:-1]),
        "CURRENT_BINDING_HELD",
    )
    seen_at = parse_time(c["observed_at"])
    need(
        timedelta(0) <= now - seen_at <= timedelta(minutes=15),
        "FRESH_CANVAS_GET_REQUIRED",
    )
    for key in ("submitted", "active", "visible", "published"):
        need(c[key] is True, "CANVAS_SCOPE_HELD")
    for key in ("excused", "protected", "edpuzzle"):
        need(c[key] is False, "CANVAS_SCOPE_HELD")
    need(
        c["kind"] == "formative" and c["submission_type"] == "online_upload",
        "UNSUPPORTED_OR_MUTABLE_SUBMISSION",
    )
    files = c["files"]
    need(type(files) is list and 1 <= len(files) <= 20, "INCOMPLETE_ATTACHMENT_SET")
    result: dict[str, dict[str, Any]] = {}
    for item in files:
        f = obj(item, {"id", "sha256", "signature", "bytes", "mime"})
        need(
            matches(f["id"], ID)
            and f["id"] not in result
            and sha_ok(f["sha256"])
            and sha_ok(f["signature"])
            and type(f["bytes"]) is int
            and 0 < f["bytes"] <= MAX_IMAGE,
            "INCOMPLETE_ATTACHMENT_SET",
        )
        need(
            type(f["mime"]) is str and f["mime"] in IMMUTABLE_RASTER,
            "NON_RASTER_REQUIRES_MANUAL_QUARANTINE",
        )
        result[f["id"]] = f
    base = {k: c[k] for k in (*BINDING, "origin_scope")}
    return {**base, "files": [result[k] for k in sorted(result)]}, result


def check_review(
    r: Any,
    scope: Any,
    scope_sha: str,
    purpose: str,
    target: str,
    binding_sha: str,
    original: str,
    clone: bytes,
    now: datetime,
) -> None:
    identity = {
        "source_lane",
        "purpose",
        "target",
        "original_sha256",
        "profile_sha256",
        "mask_version",
        "scope_binding_sha256",
    }
    verified = obj(scope, {"schema", "page_count", "expires_at_utc", *identity})
    receipt = obj(
        r,
        {
            "schema",
            "scope_sha256",
            "review_kind",
            "reviewed_at_utc",
            "pages",
            *identity,
        },
    )
    need(
        verified["schema"] == MASK_SCOPE
        and verified["source_lane"] == "canvas"
        and verified["purpose"] == purpose
        and verified["target"] == target
        and verified["original_sha256"] == original
        and verified["scope_binding_sha256"] == binding_sha
        and sha_ok(verified["profile_sha256"])
        and verified["mask_version"] == "header-mask-v1",
        "CANVAS_MASK_SCOPE_CHANGED",
    )
    need(
        type(verified["page_count"]) is int and verified["page_count"] == 1,
        "INCOMPLETE_MASK_REVIEW",
    )
    need(
        receipt["schema"] == REVIEW
        and receipt["scope_sha256"] == scope_sha
        and receipt["review_kind"] == "INDEPENDENT_ALL_PAGE"
        and all(receipt[k] == verified[k] for k in identity),
        "INDEPENDENT_MASK_REVIEW_MISMATCH",
    )
    need(
        matches(receipt["reviewed_at_utc"], SHARED_TIME)
        and matches(verified["expires_at_utc"], SHARED_TIME),
        "MASK_PROOF_TIME_HELD",
    )
    reviewed = parse_time(receipt["reviewed_at_utc"])
    expires = parse_time(verified["expires_at_utc"])
    need(
        reviewed <= now < expires <= reviewed + timedelta(days=7),
        "MASK_PROOF_TIME_HELD",
    )
    pages = receipt["pages"]
    need(type(pages) is list and len(pages) == 1, "INCOMPLETE_MASK_REVIEW")
    p = obj(
        pages[0],
        {
            "ordinal",
            "derivative_sha256",
            "width",
            "height",
            "assessment",
            "header_clear",
            "body_clear",
            "flattened",
        },
    )
    need(
        type(p["ordinal"]) is int
        and p["ordinal"] == 1
        and p["assessment"] == "VERIFIED_MASK_AND_CONTENT"
        and all(p[k] is True for k in ("header_clear", "body_clear", "flattened"))
        and type(p["width"]) is int
        and type(p["height"]) is int,
        "INCOMPLETE_MASK_REVIEW",
    )
    need(p["derivative_sha256"] == digest(clone), "DERIVATIVE_HASH_CHANGED")
    need(
        png_geometry(clone) == (p["width"], p["height"]), "DERIVATIVE_GEOMETRY_CHANGED"
    )


def qualify(
    capture: Any, claim: Any, root: Path, now: datetime, purpose: str, target: str
) -> dict[str, Any]:
    """Return aggregates only. No result from this function authorizes a send."""
    need(target in TARGETS.get(purpose, set()), "PURPOSE_OR_TARGET_NOT_ALLOWED")
    binding, expected = current_binding(capture, now)
    binding_sha = digest(canonical(binding))
    a = obj(claim, {"schema", "attempt_binding_sha256", "attachments"})
    need(
        a["schema"] == CLAIM and a["attempt_binding_sha256"] == binding_sha,
        "CANVAS_ARCHIVE_BINDING_CHANGED",
    )
    attachments = a["attachments"]
    need(
        type(attachments) is list and len(attachments) == len(expected),
        "INCOMPLETE_ATTACHMENT_SET",
    )
    seen: set[str] = set()
    paths: set[Path] = set()
    total = 0
    clone_total = 0
    for x in attachments:
        attachment = obj(
            x,
            {
                "id",
                "original",
                "clone",
                "scope",
                "scope_sha256",
                "review",
                "review_sha256",
            },
        )
        file_id = attachment["id"]
        need(
            matches(file_id, ID) and file_id in expected and file_id not in seen,
            "INCOMPLETE_ATTACHMENT_SET",
        )
        seen.add(file_id)
        paths1 = []
        for field, suffix, folder in (
            ("original", ".bin", "originals"),
            ("clone", ".png", "clones"),
            ("scope", ".bin", "scopes"),
            ("review", ".bin", "reviews"),
        ):
            name = attachment[field]
            need(
                matches(name, BASENAME) and name.endswith(suffix),
                "INVALID_PRIVATE_LOCATOR",
            )
            p = root / folder / name
            need(p not in paths, "DUPLICATE_PRIVATE_LOCATOR")
            paths.add(p)
            paths1.append(p)
        raw_path, clone_path, scope_path, review_path = paths1
        expected_file = expected[file_id]
        total += expected_file["bytes"]
        need(total <= MAX_ATTEMPT_BYTES, "LOCAL_BYTE_LIMIT")
        raw = read_private(raw_path, expected_file["bytes"])
        need(
            len(raw) == expected_file["bytes"]
            and digest(raw) == expected_file["sha256"],
            "ORIGINAL_HASH_CHANGED",
        )
        # The initial slice deliberately qualifies static, single-image PNG originals only.
        chunks = single_png_chunks(raw, "ORIGINAL_MULTIFRAME_OR_STRUCTURE_HELD")
        saw_data = False
        for kind, payload in chunks:
            if kind == b"IHDR":
                need(len(payload) == 13, "ORIGINAL_MULTIFRAME_OR_STRUCTURE_HELD")
            if kind == b"IDAT":
                saw_data = saw_data or bool(payload)
        need(saw_data, "ORIGINAL_MULTIFRAME_OR_STRUCTURE_HELD")
        clone = read_private(clone_path, MAX_CLONE)
        total += len(clone)
        clone_total += len(clone)
        need(
            total <= MAX_ATTEMPT_BYTES and clone_total <= MAX_CLONE_BUNDLE,
            "LOCAL_BYTE_LIMIT",
        )
        need(digest(clone) != expected_file["sha256"], "DERIVATIVE_MUST_BE_SEPARATE")
        scope = pinned(scope_path, attachment["scope_sha256"], 65536)
        r = pinned(review_path, attachment["review_sha256"], 65536)
        check_review(
            r,
            scope,
            attachment["scope_sha256"],
            purpose,
            target,
            binding_sha,
            expected_file["sha256"],
            clone,
            now,
        )
    return {
        "status": "MASKED_CLONES_QUALIFIED",
        "originals_checked": len(seen),
        "derivatives_checked": len(seen),
        "purpose": purpose,
        "send_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--current-sha256", required=True)
    parser.add_argument("--claim", required=True, type=Path)
    parser.add_argument("--claim-sha256", required=True)
    parser.add_argument("--purpose", required=True, choices=sorted(TARGETS))
    parser.add_argument(
        "--target", required=True, choices=sorted(set().union(*TARGETS.values()))
    )
    args = parser.parse_args()
    try:
        result = qualify(
            pinned(args.current, args.current_sha256),
            pinned(args.claim, args.claim_sha256),
            args.claim.parent,
            datetime.now(UTC),
            args.purpose,
            args.target,
        )
    except MaskHold as exc:
        print(
            canonical(
                {"status": "HELD", "reason": str(exc), "send_authorized": False}
            ).decode()
        )
        return 2
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, zlib.error):
        print(
            canonical(
                {
                    "status": "HELD",
                    "reason": "LOCAL_PROOF_UNAVAILABLE",
                    "send_authorized": False,
                }
            ).decode()
        )
        return 2
    print(canonical(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
