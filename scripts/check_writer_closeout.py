"""Compare the installed ordinary writer across a source closeout, entirely offline."""

import argparse
import hashlib
import json
import os
import stat
import sys
import tomllib
from pathlib import Path

CONTRACT = "canvas-writer-closeout-v1"


class Hold(Exception):
    """A fixed diagnostic that can be printed without disclosing operator data."""


def fingerprint(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> str:
    if not path.is_file():
        raise Hold("required file unavailable")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def walk_error(error: OSError) -> None:
    raise error


def installed_files(root: Path, *subdirs: str) -> dict[str, str]:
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
                if path.is_symlink() or not path.is_file():
                    raise Hold("unexpected installation file type")
                result[path.relative_to(root).as_posix()] = file_sha(path)
    return result


def observe(config: Path, skill: Path) -> dict[str, str]:
    entry = tomllib.loads(config.read_text(encoding="utf-8"))["mcp_servers"][
        "canvas-writer"
    ]
    profiles = json.loads((skill / "profiles.json").read_bytes())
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
    if not os.access(interpreter, os.X_OK):
        raise Hold("interpreter unavailable")
    interpreter_sha = file_sha(interpreter)
    if interpreter_sha != profiles["interpreter_sha256"]:
        raise Hold("interpreter pin mismatch")
    pins = route["pins"]
    if not isinstance(pins, dict) or launcher not in pins:
        raise Hold("missing launcher pin")
    source = installed_files(release, "src", "scripts")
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
        if name.endswith(".private.json"):
            info = path.stat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != 1
                or info.st_mode & 0o077
            ):
                raise Hold("private writer pin ownership or permissions changed")
        actual = source[name] if name in source else file_sha(path)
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
        info = args.baseline.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o077
        ):
            raise Hold("single owner-only regular baseline required")
        baseline = json.loads(args.baseline.read_bytes())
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
