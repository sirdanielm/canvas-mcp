"""Render argv for an operator-owned macOS GET or archive launcher."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

# Store this prelude and both reviewed digests in the trusted launcher template.
# The interpreter executes the bytes it hashed, without importing the bootstrap
# from the project environment or reopening its path after verification.
_VERIFY_BOOTSTRAP = """\
import hashlib, os, stat, sys
path, expected = sys.argv[1:3]
try:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
            raise ValueError
        data = stream.read(1024 * 1024 + 1)
    if len(data) != info.st_size or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError
except (OSError, ValueError):
    sys.exit("HELD: runtime bootstrap could not be verified")
sys.argv = [path, *sys.argv[3:]]
__file__ = path
exec(compile(data, path, "exec"), globals())
"""
_ROLE_ENTRY = {
    "get": "scripts/sdm_gradebook_worker.py",
    "archive": "local_gradebooks/canvas_archive/tools/refresh_workflow.py",
}


def role_arguments(
    source: Path,
    pin: Path,
    pin_sha256: str,
    release_manifest: Path,
    release_sha256: str,
    bootstrap_sha256: str,
    role: str,
    role_args: Sequence[str],
) -> list[str]:
    """Build a reviewed argv vector, leaving launch, installation and service data alone."""
    if role not in _ROLE_ENTRY:
        raise ValueError("Unsupported runtime role.")
    for path in (source, pin, release_manifest):
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError(
                "Runtime installation paths must be absolute and canonical."
            )
    for digest in (pin_sha256, release_sha256, bootstrap_sha256):
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(
                "Expected a lowercase SHA-256 digest for each runtime input."
            )
    if role == "get" and (
        len(role_args) != 4
        or role_args[0] != "--config"
        or not Path(role_args[1]).is_absolute()
        or ".." in Path(role_args[1]).parts
        or list(role_args[2:]) != ["--get-only", "run"]
    ):
        raise ValueError(
            "The GET launcher requires an absolute config and GET-only run."
        )
    return [
        "/usr/bin/python3",
        "-ISB",
        "-c",
        _VERIFY_BOOTSTRAP,
        str(source / "scripts/sdm_macos_role_runtime.py"),
        bootstrap_sha256,
        "exec",
        "--source",
        str(source),
        "--pin",
        str(pin),
        "--expected-pin-sha256",
        pin_sha256,
        "--release-manifest",
        str(release_manifest),
        "--expected-release-sha256",
        release_sha256,
        "--role",
        role,
        "--",
        str(source / _ROLE_ENTRY[role]),
        *role_args,
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--pin", type=Path, required=True)
    parser.add_argument("--expected-pin-sha256", required=True)
    parser.add_argument("--release-manifest", type=Path, required=True)
    parser.add_argument("--expected-release-sha256", required=True)
    parser.add_argument("--expected-bootstrap-sha256", required=True)
    parser.add_argument("--role", choices=tuple(_ROLE_ENTRY), required=True)
    parser.add_argument("role_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.role_args and args.role_args[0] != "--":
        parser.error("Separate the role arguments with --.")
    try:
        arguments = role_arguments(
            args.source,
            args.pin,
            args.expected_pin_sha256,
            args.release_manifest,
            args.expected_release_sha256,
            args.expected_bootstrap_sha256,
            args.role,
            args.role_args[1:],
        )
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(arguments))
    return 0


if __name__ == "__main__":
    sys.exit(main())
