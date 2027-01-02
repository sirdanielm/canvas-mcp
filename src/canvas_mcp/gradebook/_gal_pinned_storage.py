"""Read-only, exact-byte locators for the private evidence workspace.

The locator is not an identity or a grading authority. Historical provenance is
not an address; an explicitly requested legacy_path is a *missing-only* bridge.
One verified object may be cited by several independent occurrences/receipts.
No writes, installation, directory creation, cache materialization or network.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import zlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

HEX = re.compile(r"[a-f0-9]{64}")
# Both the encoded read and the recovered output are bounded. Larger originals
# and databases need a separate streaming/path or SQLite binding, not this
# in-memory receipt/aggregate reader.
MAX_BYTES = 128 * 1024 * 1024
CHUNK = 64 * 1024
Identity = tuple[int, int, int, int]
Signature = tuple[int, int, int, int, int, int, int, int]
Edge = tuple[int, str, os.stat_result]


class StorageHold(ValueError):
    """Unsafe, ambiguous, changed, invalid, or over-limit evidence."""


class _Missing(Exception):
    """A strictly checked component is absent (not a dangling symlink)."""


def _require(ok: object) -> None:
    if not ok:
        raise StorageHold("Pinned evidence unavailable")


def _pin(value: object) -> str:
    _require(type(value) is str and HEX.fullmatch(value) is not None)
    return cast(str, value)


def _size(value: object, limit: int) -> int:
    _require(type(value) is int and 0 <= value <= limit)
    return cast(int, value)


def _parts(value: object, absolute: bool) -> list[str]:
    # Plain POSIX lexical paths only. Reject parse-time normalization, traversal,
    # alternate separators and all control characters, including NUL.
    _require(
        type(value) is str
        and 0 < len(value) <= 4096
        and value.startswith("/") == absolute
        and "\\" not in value
        and all(ord(c) >= 32 and ord(c) != 127 for c in value)
    )
    path = cast(str, value)
    parts = (path[1:] if absolute else path).split("/")
    _require(all(p not in ("", ".", "..") for p in parts))
    return parts


def _private(s: os.stat_result) -> bool:
    return s.st_uid == os.getuid() and not s.st_mode & 0o077


def _id(s: os.stat_result) -> Identity:
    return s.st_dev, s.st_ino, s.st_mode, s.st_uid


def _sig(s: os.stat_result) -> Signature:
    return (*_id(s), s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _supported() -> None:
    _require(
        all(
            hasattr(os, attr)
            for attr in ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK", "O_CLOEXEC")
        )
        and os.open in os.supports_dir_fd
        and os.stat in os.supports_dir_fd
        and os.stat in os.supports_follow_symlinks
    )


@contextmanager
def _owned_fd(path: str, flags: int, *, dir_fd: int | None = None) -> Iterator[int]:
    """One handle, one owner, and a guaranteed close on every exit path."""
    fd = os.open(path, flags, dir_fd=dir_fd)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _walk_open(
    parts: Sequence[str],
    index: int,
    parent: int,
    flags: int,
    directory: bool,
    private_from: int | None,
    expected_root: Identity | None,
    edges: list[Edge],
) -> Iterator[int]:
    """Lexically own each directory and file handle until the leaf read exits."""
    if index == len(parts):
        yield parent
        return
    name = parts[index]
    mode_dir = directory or index < len(parts) - 1
    try:
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        for p, n, s in edges:
            _require(_id(os.stat(n, dir_fd=p, follow_symlinks=False)) == _id(s))
        raise _Missing from None
    _require(
        stat.S_ISDIR(before.st_mode)
        if mode_dir
        else stat.S_ISREG(before.st_mode) and before.st_nlink == 1
    )
    if not mode_dir or private_from is not None and index >= private_from:
        _require(_private(before))
    # A missing edge after lstat means an unstable path, not legitimate absence.
    try:
        with _owned_fd(
            name, flags | (os.O_DIRECTORY if mode_dir else 0), dir_fd=parent
        ) as fd:
            opened = os.fstat(fd)
            _require(
                (_id(opened) == _id(before))
                if mode_dir
                else (_sig(opened) == _sig(before))
            )
            if expected_root is not None and index == private_from:
                _require(_id(opened) == expected_root)
            edges.append((parent, name, opened))
            with _walk_open(
                parts,
                index + 1,
                fd,
                flags,
                directory,
                private_from,
                expected_root,
                edges,
            ) as leaf:
                yield leaf
    except FileNotFoundError:
        raise StorageHold("Pinned evidence unavailable") from None


@contextmanager
def _open_path(
    parts: Sequence[str],
    directory: bool = False,
    private_from: int | None = None,
    expected_root: Identity | None = None,
) -> Iterator[tuple[int, os.stat_result]]:
    """Walk once via no-follow directory handles; validate links before/after.

    Root / is the only absolute anchor. No-follow on every component,
    no special files, and directory identities rechecked against parent fds.
    On absence after a valid prefix, return a distinct internal condition;
    *any* unsafe existing component fails closed instead of enabling fallback.
    """
    _supported()
    # A bounded ownership chain also prevents recursion exhaustion and absurd
    # descriptor fan-out on hostile paths. Normal evidence paths are shallow.
    _require(len(parts) <= 128)
    edges: list[Edge] = []
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        with _owned_fd("/", flags | os.O_DIRECTORY) as root:
            with _walk_open(
                parts, 0, root, flags, directory, private_from, expected_root, edges
            ) as fd:
                yield fd, os.fstat(fd)
                # Ensure read did not silently follow a removed/replaced/changed
                # path (including ancestors); names remain linked to the opened object.
                for i, (p, n, old) in enumerate(edges):
                    current = os.stat(n, dir_fd=p, follow_symlinks=False)
                    if i == len(edges) - 1 and not directory:
                        _require(_sig(current) == _sig(old) == _sig(os.fstat(fd)))
                    else:
                        _require(_id(current) == _id(old))
    except OSError:
        # No path details in our held error; never treat generic filesystem
        # failures as absence.
        raise StorageHold("Pinned evidence unavailable") from None


def _decode(
    fd: int,
    s: os.stat_result,
    *,
    encoding: str,
    raw_length: int,
    raw_sha256: str,
    encoded_length: int,
    encoded_sha256: str,
) -> bytes:
    _require(s.st_size == encoded_length)
    encoded_digest = hashlib.sha256()
    raw_digest = hashlib.sha256()
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    result = bytearray()
    encoded_seen = 0
    while True:
        # The extra byte detects an oversized/growing source without
        # allocating or reading an unbounded file.
        chunk = os.read(fd, min(CHUNK, encoded_length - encoded_seen + 1))
        if not chunk:
            break
        encoded_seen += len(chunk)
        _require(encoded_seen <= encoded_length)
        encoded_digest.update(chunk)
        if decoder is not None:
            _require(not decoder.eof)
            try:
                out = decoder.decompress(chunk, raw_length - len(result) + 1)
            except zlib.error:
                raise StorageHold("Pinned evidence unavailable") from None
            # A single member is canonical. Concatenated members, residue,
            # an incomplete trailer or an expansion over the raw-size pin hold.
            _require(not decoder.unconsumed_tail and not decoder.unused_data)
        else:
            out = chunk
        _require(len(result) + len(out) <= raw_length)
        result.extend(out)
        raw_digest.update(out)
    _require(
        encoded_seen == encoded_length and encoded_digest.hexdigest() == encoded_sha256
    )
    _require(decoder is None or decoder.eof)
    _require(len(result) == raw_length and raw_digest.hexdigest() == raw_sha256)
    _require(_sig(os.fstat(fd)) == _sig(s))
    return bytes(result)


class PinnedStorage:
    """A private, explicitly configured workspace with relative locators.

    Raw locator: {"relative": "...", "encoding": "raw", "length": N}
    Gzip locator: same fields plus encoded_length and encoded_sha256.
    The raw SHA-256 pin is supplied by the existing consumer/receipt; keeping
    it outside the locator avoids two conflicting raw-content identities.

    Optional provenance_path is an absolute historical label, never opened.
    Optional legacy_path is an explicit, exact missing-only compatibility
    primary path; if present, its bytes must match the raw pin and length.
    No implicit search, alternate-list, last-writer-wins, or fallback on a
    corrupt/unsafe/present primary. Select just one approved relative alias.
    """

    def __init__(self, root: str | Path) -> None:
        self._parts = tuple(_parts(os.fspath(root), True))
        try:
            with _open_path(
                self._parts, directory=True, private_from=len(self._parts) - 1
            ) as (_, s):
                self._root_id = _id(s)
        except _Missing:
            raise StorageHold("Pinned evidence unavailable") from None

    def read(
        self,
        locator: dict[str, Any],
        sha256: str,
        max_bytes: int,
        *,
        max_encoded_bytes: int | None = None,
    ) -> bytes:
        _require(type(locator) is dict)
        _require(type(max_bytes) is int and 0 <= max_bytes <= MAX_BYTES)
        if max_encoded_bytes is None:
            max_encoded_bytes = min(MAX_BYTES, max_bytes + CHUNK)
        _require(type(max_encoded_bytes) is int and 0 <= max_encoded_bytes <= MAX_BYTES)
        raw_sha = _pin(sha256)
        encoding = cast(str, locator.get("encoding"))
        _require(type(encoding) is str and encoding in ("raw", "gzip"))
        required = {"relative", "encoding", "length"}
        if encoding == "gzip":
            required |= {"encoded_length", "encoded_sha256"}
        _require(
            required <= set(locator) <= required | {"legacy_path", "provenance_path"}
        )
        rel = tuple(_parts(locator["relative"], False))
        raw_length = _size(locator["length"], max_bytes)
        encoded_length = (
            _size(locator["encoded_length"], max_encoded_bytes)
            if encoding == "gzip"
            else raw_length
        )
        encoded_sha = _pin(locator["encoded_sha256"]) if encoding == "gzip" else raw_sha
        if "provenance_path" in locator:
            _parts(
                locator["provenance_path"], True
            )  # syntax only, no filesystem operations
        legacy_absent = None
        if "legacy_path" in locator:
            absolute = tuple(_parts(locator["legacy_path"], True))
            _require(absolute != self._parts + rel)
            try:
                with _open_path(absolute) as (fd, s):
                    return _decode(
                        fd,
                        s,
                        encoding="raw",
                        raw_length=raw_length,
                        raw_sha256=raw_sha,
                        encoded_length=raw_length,
                        encoded_sha256=raw_sha,
                    )
            except _Missing:
                legacy_absent = absolute
        try:
            with _open_path(
                self._parts + rel,
                private_from=len(self._parts) - 1,
                expected_root=self._root_id,
            ) as (fd, s):
                raw = _decode(
                    fd,
                    s,
                    encoding=encoding,
                    raw_length=raw_length,
                    raw_sha256=raw_sha,
                    encoded_length=encoded_length,
                    encoded_sha256=encoded_sha,
                )
            if legacy_absent is not None:
                # An original appearing while the alias was read is a race,
                # not an unambiguous missing-only resolution.
                try:
                    with _open_path(legacy_absent):
                        raise StorageHold("Pinned evidence unavailable")
                except _Missing:
                    pass
            return raw
        except _Missing:
            raise StorageHold("Pinned evidence unavailable") from None
