"""Optional immutable GAL receipt archive for the native content-addressed Store.

The binding is private state, never source. A native artifact ID remains the
canonical semantic digest; the additional raw and gzip pins are independent
integrity claims. A missing primary is the only permitted fallback condition.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, cast

from ._gal_pinned_storage import (
    PinnedStorage,
    StorageHold,
    _Missing,
    _open_path,
    _parts,
)
from .client import GradebookError
from .model import digest

BINDING = ".gal-refresh-archive.json"
MAX_INDEX = 1024 * 1024
MAX_ARTIFACT = 80_000_000
HEX = re.compile(r"[a-f0-9]{64}")


def _check(v: Any) -> None:
    if not v:
        raise GradebookError("Refresh archive is unavailable or invalid.")


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = {}
    for k, v in pairs:
        _check(k not in out)
        out[k] = v
    return out


def _json(b: bytes) -> dict[str, Any]:
    obj = json.loads(b.decode("utf-8"), object_pairs_hook=_pairs)
    _check(type(obj) is dict)
    return cast(dict[str, Any], obj)


def _hex(v: Any) -> bool:
    return type(v) is str and HEX.fullmatch(v) is not None


def _n(v: Any, maximum: int) -> bool:
    return type(v) is int and 0 < v <= maximum


def _bounded(fd: int, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        block = os.read(fd, min(65536, size - len(data)))
        _check(block)
        data.extend(block)
    _check(not os.read(fd, 1))
    return bytes(data)


def _index(storage: PinnedStorage, cfg: dict[str, Any], root: Path) -> dict[str, Any]:
    _check(
        set(cfg)
        == {"schema", "store_root", "archive_root", "index_sha256", "index_length"}
        and type(cfg["schema"]) is int
        and cfg["schema"] == 1
        and cfg["store_root"] == str(root)
        and _hex(cfg["index_sha256"])
        and _n(cfg["index_length"], MAX_INDEX)
    )
    # Archive lives in a distinct private root, never within the source store.
    archive = Path(cfg["archive_root"])
    _check(
        archive.is_absolute()
        and not archive.is_relative_to(root)
        and not root.is_relative_to(archive)
    )
    raw = storage.read(
        {"relative": "index.json", "encoding": "raw", "length": cfg["index_length"]},
        cfg["index_sha256"],
        MAX_INDEX,
    )
    index = _json(raw)
    _check(
        set(index) == {"schema", "store_root", "entries"}
        and type(index["schema"]) is int
        and index["schema"] == 1
        and index["store_root"] == str(root)
        and type(index["entries"]) is dict
        and 0 < len(index["entries"]) <= 4000
    )
    seen_raw, seen_gzip = set(), set()
    for ident, p in index["entries"].items():
        _check(
            _hex(ident)
            and type(p) is dict
            and set(p) == {"sha256", "length", "encoded_sha256", "encoded_length"}
            and _hex(p["sha256"])
            and _hex(p["encoded_sha256"])
            and _n(p["length"], MAX_ARTIFACT)
            and _n(p["encoded_length"], MAX_ARTIFACT)
            and p["sha256"] not in seen_raw
            and p["encoded_sha256"] not in seen_gzip
        )
        seen_raw.add(p["sha256"])
        seen_gzip.add(p["encoded_sha256"])
    return cast(dict[str, Any], index["entries"])


def decode_archive(raw: bytes, ident: str) -> dict[str, Any]:
    # Native Store.load uses json.loads then model.digest. Keep that contract,
    # including semantic identity independent of whitespace. Duplicate keys
    # cannot be admitted by migration; strict parsing also prevents ambiguity.
    try:
        value = _json(raw)
        _check(digest(value) == ident)
        return value
    except (ValueError, UnicodeError, TypeError, OverflowError, RecursionError) as exc:
        raise GradebookError("Refresh archive semantic digest unavailable.") from exc


def archived_bytes(root: Path, artifact_id: str) -> bytes | None:
    """Return the exact pinned refresh bytes, or None for an unindexed ID.

    Existing primary bytes are checked against the raw archive pin; a changed
    present primary is held even if its native semantic digest happens to match.
    """
    _check(_hex(artifact_id))
    root = root.absolute()
    try:
        (root / BINDING).lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GradebookError("Refresh archive binding unavailable.") from exc
    try:
        parts = _parts(str(root / BINDING), True)
        # Strict owner/private root and leaf; every ancestor no-follow.
        with _open_path(parts, private_from=len(parts) - 2) as (fd, s):
            _check(_n(s.st_size, 8192))
            cfg = _json(_bounded(fd, s.st_size))
            _check(type(cfg.get("archive_root")) is str)
            store = PinnedStorage(cfg["archive_root"])
            entries = _index(store, cfg, root)
            if artifact_id not in entries:
                return None
            p = entries[artifact_id]
            locator = {
                "relative": f"objects/refresh-{artifact_id}.json.gz",
                "encoding": "gzip",
                "length": p["length"],
                "encoded_sha256": p["encoded_sha256"],
                "encoded_length": p["encoded_length"],
                "legacy_path": str(root / f"refresh-{artifact_id}.json"),
            }
            raw = store.read(
                locator, p["sha256"], MAX_ARTIFACT, max_encoded_bytes=MAX_ARTIFACT
            )
            return raw
    except _Missing as exc:
        raise GradebookError("Refresh archive binding changed.") from exc
    except (
        StorageHold,
        OSError,
        ValueError,
        UnicodeError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
    ) as exc:
        raise GradebookError("Refresh archive is unavailable or invalid.") from exc
