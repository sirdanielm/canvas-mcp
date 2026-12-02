"""Compare the installed ordinary writer across a source closeout, entirely offline."""

import argparse
import hashlib
import json
import os
import stat
import sys
import tomllib
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

CONTRACT = "canvas-writer-closeout-v1"


class Hold(Exception):
    """A fixed diagnostic that can be printed without disclosing operator data."""


def fingerprint(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def file_version(info: os.stat_result) -> tuple[int, ...]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def regular_input(
    path: Path, *, reason: str, follow_links: bool = False, owner_only: bool = False
) -> Iterator[BinaryIO]:
    """Qualify the opened file before reading it, then check it still names the same version."""
    flags = os.O_RDONLY | os.O_NONBLOCK
    if not follow_links:
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise Hold(reason) from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (
            owner_only
            and (
                info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077
            )
        ):
            raise Hold(reason)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream
        current = path.stat(follow_symlinks=follow_links)
        after = file_version(os.fstat(fd))
        if file_version(info) != after or after != file_version(current):
            raise Hold("input changed during observation")
    finally:
        os.close(fd)


def file_sha(path: Path, *, private_pin: bool = False) -> str:
    reason = (
        "private writer pin ownership or permissions changed"
        if private_pin
        else "unexpected installation file type"
    )
    with regular_input(path, reason=reason, owner_only=private_pin) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def walk_error(error: OSError) -> None:
    raise error


def installed_files(
    root: Path, *subdirs: str, private_pins: Collection[Path] = ()
) -> dict[str, str]:
    result = {}
    for dirname in subdirs:
        directory = root / dirname
        if not directory.is_dir() or directory.is_symlink():
            raise Hold("installation directory unavailable")
        for here, dirs, files in os.walk(directory, onerror=walk_error):
            if any((Path(here) / d).is_symlink() for d in dirs):
                raise Hold("unexpected installation directory link")
            for name in files:
                path = Path(here) / name
                result[path.relative_to(root).as_posix()] = file_sha(
                    path, private_pin=path in private_pins
                )
    return result


def observe(config: Path, skill: Path) -> dict[str, str]:
    with regular_input(
        config, reason="writer registration unavailable", follow_links=True
    ) as stream:
        entry = tomllib.load(stream)["mcp_servers"]["canvas-writer"]
    with regular_input(
        skill / "profiles.json", reason="skill profiles unavailable", follow_links=True
    ) as stream:
        profiles = json.load(stream)
    route = profiles["attempted"]
    interpreter = Path(profiles["interpreter"])
    release = Path(route["checkout"])
    launcher = route["launcher"]
    if not release.is_absolute() or not interpreter.is_absolute():
        raise Hold("absolute installed paths required")
    if entry["command"] != str(interpreter) or entry["args"] != [
        "-I",
        "-B",
        str(release / launcher),
    ]:
        raise Hold("registered writer and attempted skill disagree")
    gate = entry.get("env", {}).get("CANVAS_WRITER_ENABLED", "false")
    if gate not in ("true", "false"):
        raise Hold("unrecognized writer enable setting")
    with regular_input(
        interpreter, reason="interpreter unavailable", follow_links=True
    ) as stream:
        if not os.access(interpreter, os.X_OK):
            raise Hold("interpreter unavailable")
        interpreter_sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if interpreter_sha != profiles["interpreter_sha256"]:
        raise Hold("interpreter pin mismatch")
    pins = route["pins"]
    if not isinstance(pins, dict) or launcher not in pins:
        raise Hold("missing launcher pin")
    private_pins = {release / name for name in pins if name.endswith(".private.json")}
    source = installed_files(release, "src", "scripts", private_pins=private_pins)
    helpers = installed_files(skill, "scripts")
    if "scripts/profile.py" not in helpers:
        raise Hold("installed skill launcher unavailable")
    for name, expected in pins.items():
        relative = Path(name)
        path = release / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.resolve() != release.resolve() / relative
        ):
            raise Hold("pin outside installed release or linked pin")
        actual = (
            source[name]
            if name in source
            else file_sha(path, private_pin=path in private_pins)
        )
        if actual != expected:
            raise Hold("installed file does not match reviewed skill pin")
    return {
        "registration": fingerprint(entry),
        "attempted_profile": fingerprint(route),
        "interpreter": fingerprint([str(interpreter.resolve()), interpreter_sha]),
        "skill_scripts": fingerprint(helpers),
        "release_source": fingerprint([str(release.resolve()), source]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("snapshot", "verify"))
    parser.add_argument(
        "baseline", type=Path, help="new private file for this closeout"
    )
    parser.add_argument(
        "--config", type=Path, default=Path.home() / ".codex/config.toml"
    )
    parser.add_argument(
        "--skill",
        type=Path,
        default=Path.home() / ".codex/skills/canvas-grade-feedback",
    )
    args = parser.parse_args(argv)
    try:
        if os.name != "posix":
            raise Hold("POSIX file ownership required for this installed writer")
        current = observe(args.config, args.skill)
        if args.operation == "snapshot":
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
            with os.fdopen(
                os.open(args.baseline, flags, 0o600), "w", encoding="utf-8"
            ) as stream:
                json.dump({"contract": CONTRACT, "components": current}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            print("Saved writer installation baseline.")
            return 0
        with regular_input(
            args.baseline,
            reason="single owner-only regular baseline required",
            owner_only=True,
        ) as stream:
            baseline = json.load(stream)
        if (
            baseline["contract"] != CONTRACT
            or not isinstance(baseline["components"], dict)
            or baseline["components"].keys() != current.keys()
        ):
            raise Hold("unrecognized baseline")
        changes = [
            name
            for name, value in current.items()
            if baseline["components"][name] != value
        ]
        if changes:
            raise Hold("changed installation components: " + ", ".join(changes))
        print(
            "Verified writer registration, skill, interpreter, pins and release source match baseline."
        )
        return 0
    except Hold as exc:
        print(f"HOLD: {exc}", file=sys.stderr)
    except FileExistsError:
        print("HOLD: baseline already exists", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        print(
            "HOLD: required configuration, release or baseline unavailable or invalid",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
