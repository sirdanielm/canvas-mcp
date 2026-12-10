"""Fail-closed runtime admission for the local GET worker and private archive.

This stdlib bootstrap runs under the absolute macOS system Python, not under a
project venv. It only reads installer-owned material and performs no downloads,
credential access or installation. The role's recorded venv is used verbatim.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

_SHA = re.compile(r"[0-9a-f]{64}")
_VERSION = re.compile(r"3\.(?:1[1-4])\.\d{1,3}")
_ROLE_SCRIPT = {
    "get": "scripts/sdm_gradebook_worker.py",
    "archive": "local_gradebooks/canvas_archive/tools/refresh_workflow.py",
}
_FIELDS = {
    "schema",
    "role",
    "source",
    "version",
    "platform",
    "provenance",
    "python_sha256",
    "artifact_sha256",
    "lock_sha256",
}


class RuntimeHold(RuntimeError):
    """A local admission hold; messages intentionally exclude private paths."""


@dataclass(frozen=True)
class RuntimeBinding:
    executable: Path
    base_executable: Path
    python_sha256: str
    version: str
    lock_sha256: str
    pin_sha256: str


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise RuntimeHold(reason)


def _directory(path: Path) -> Path:
    info = path.lstat()
    _require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o022
        and path.resolve(strict=True) == path,
        "RUNTIME_DIRECTORY_UNSAFE",
    )
    return path


def _open_regular(path: Path, *, private: bool = False) -> int:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        _require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and not info.st_mode & (0o077 if private else 0o022)
            and path.resolve(strict=True) == path,
            "RUNTIME_FILE_UNSAFE",
        )
    except BaseException:
        os.close(fd)
        raise
    return fd


def _read(path: Path, *, private: bool = False, limit: int = 8192) -> bytes:
    with os.fdopen(_open_regular(path, private=private), "rb") as stream:
        value = stream.read(limit + 1)
    _require(len(value) <= limit, "RUNTIME_FILE_OVERSIZE")
    return value


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with os.fdopen(_open_regular(path), "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _object(items: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for name, value in items:
        _require(name not in out, "RUNTIME_PIN_DUPLICATE_KEY")
        out[name] = value
    return out


def read_runtime(
    pin_path: Path,
    source: Path,
    role: str,
    *,
    home: Path | None = None,
    require_venv: bool = True,
) -> RuntimeBinding:
    """Validate a reviewed release seal, including the role-specific venv.

    The early installer check (require_venv=False) admits only the immutable
    base and locked source, before frozen sync creates the venv.
    """
    _require(
        sys.platform == "darwin"
        and all(getattr(os, name, None) for name in ("O_NOFOLLOW", "O_NONBLOCK", "getuid")),
        "RUNTIME_PLATFORM_UNSUPPORTED",
    )
    try:
        return _read_runtime(
            pin_path,
            source,
            role,
            home=home,
            require_venv=require_venv,
        )
    except (OSError, ValueError, TypeError) as error:
        raise RuntimeHold("RUNTIME_PIN_OR_ARTIFACT_UNAVAILABLE") from error


def _read_runtime(
    pin_path: Path,
    source: Path,
    role: str,
    *,
    home: Path | None,
    require_venv: bool,
) -> RuntimeBinding:
    _require(role in _ROLE_SCRIPT, "RUNTIME_ROLE_UNSUPPORTED")
    source = _directory(source.absolute())
    raw = _read(pin_path.absolute(), private=True)
    pin = json.loads(raw, object_pairs_hook=_object)
    _require(
        isinstance(pin, dict)
        and set(pin) == _FIELDS
        and type(pin["schema"]) is int
        and pin["schema"] == 1
        and pin["role"] == role
        and pin["source"] == str(source)
        and pin["platform"] == "macos-arm64"
        and pin["provenance"] == "python-build-standalone",
        "RUNTIME_PIN_UNSUPPORTED_OR_WRONG_ROLE",
    )
    version = pin["version"]
    _require(
        isinstance(version, str) and bool(_VERSION.fullmatch(version)),
        "RUNTIME_VERSION_UNSUPPORTED",
    )
    candidate, artifact, lock = (
        pin[key] for key in ("python_sha256", "artifact_sha256", "lock_sha256")
    )
    _require(
        all(
            isinstance(v, str) and _SHA.fullmatch(v)
            for v in (candidate, artifact, lock)
        ),
        "RUNTIME_DIGEST_UNSUPPORTED",
    )
    owner_home = (home or Path.home()).resolve(strict=True)
    prefix = owner_home
    for component in (".local", "share", "canvas-authoring", "pinned-runtimes"):
        prefix = _directory(prefix / component)
    runtime = _directory(prefix / f"cpython-{version}-macos-arm64-{candidate}")
    base = _directory(runtime / "python")
    base_executable = base / f"bin/python{version.rsplit('.', 1)[0]}"
    _require(
        _sha(base_executable) == candidate and os.access(base_executable, os.X_OK),
        "RUNTIME_EXECUTABLE_DIGEST_MISMATCH",
    )
    _require(
        _sha(runtime / "release-artifact.tar.gz") == artifact,
        "RUNTIME_ARTIFACT_DIGEST_MISMATCH",
    )
    _require(_sha(source / "uv.lock") == lock, "RUNTIME_LOCK_DIGEST_MISMATCH")
    source_id = hashlib.sha256(os.fsencode(source)).hexdigest()
    project = (
        source / ".venv" if role == "get" else runtime / f"archive-{source_id}-{lock}"
    )
    executable = project / "bin/python"
    if require_venv:
        _directory(project)
        _directory(project / "bin")
        _require(
            executable.is_symlink() and os.readlink(executable) == str(base_executable),
            "RUNTIME_VENV_EXECUTABLE_MISMATCH",
        )
        cfg = _read(project / "pyvenv.cfg").decode("utf-8")
        parts = [line.partition(" = ") for line in cfg.splitlines()]
        pairs = {key: value for key, sep, value in parts if sep}
        _require(
            len(pairs) == sum(bool(sep) for _key, sep, _value in parts)
            and pairs.get("version_info") == version
            and pairs.get("home") == str(base_executable.parent)
            and pairs.get("include-system-site-packages") == "false",
            "RUNTIME_VENV_CONFIGURATION_MISMATCH",
        )
    return RuntimeBinding(
        executable,
        base_executable,
        candidate,
        version,
        lock,
        hashlib.sha256(raw).hexdigest(),
    )


def resolve_runtime(
    pin_path: Path,
    source: Path,
    role: str,
    *,
    home: Path | None = None,
) -> RuntimeBinding:
    return read_runtime(pin_path, source, role, home=home)


def get_program_arguments(
    source: Path,
    config_path: Path,
    pin_path: Path,
    pin_sha256: str,
) -> list[str]:
    """Store the sealed pin in the GET-only LaunchAgent, not a floating venv."""
    _require(bool(_SHA.fullmatch(pin_sha256)), "RUNTIME_PIN_DIGEST_UNSUPPORTED")
    return [
        "/usr/bin/python3",
        "-IB",
        str(source / "scripts/sdm_local_runtime.py"),
        "exec",
        "--source",
        str(source),
        "--pin",
        str(pin_path),
        "--role",
        "get",
        "--expected-pin-sha256",
        pin_sha256,
        "--",
        str(source / _ROLE_SCRIPT["get"]),
        "--config",
        str(config_path),
        "--get-only",
        "run",
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("verify", "exec"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--pin", type=Path, required=True)
    parser.add_argument("--role", choices=tuple(_ROLE_SCRIPT), required=True)
    parser.add_argument("--expected-pin-sha256")
    parser.add_argument(
        "--before-venv",
        action="store_true",
        help="Verify base and lock during frozen provisioning; never execute",
    )
    parser.add_argument(
        "--print-install-paths",
        action="store_true",
        help="Include paths in local operator-only verify output",
    )
    # parse_known_args retains command as exact argv without a second shell parse.
    args, command = parser.parse_known_args()
    try:
        _require(
            args.action == "verify"
            or not (args.before_venv or args.print_install_paths),
            "RUNTIME_EXEC_REQUIRES_COMPLETE_VENV",
        )
        binding = read_runtime(
            args.pin, args.source, args.role, require_venv=not args.before_venv
        )
        if args.expected_pin_sha256 is not None:
            _require(
                binding.pin_sha256 == args.expected_pin_sha256, "RUNTIME_PIN_CHANGED"
            )
        if args.action == "verify":
            _require(not command, "RUNTIME_UNEXPECTED_COMMAND")
            report = {
                "state": "RUNTIME_BASE_VERIFIED"
                if args.before_venv
                else "RUNTIME_VERIFIED",
                "version": binding.version,
                "python_sha256": binding.python_sha256,
                "pin_sha256": binding.pin_sha256,
            }
            if args.print_install_paths:
                report.update(
                    base_executable=str(binding.base_executable),
                    project_environment=str(binding.executable.parents[1]),
                )
            print(json.dumps(report, sort_keys=True))
            return 0
        permitted = args.source.absolute() / _ROLE_SCRIPT[args.role]
        _require(
            len(command) >= 2 and command[0] == "--" and Path(command[1]) == permitted,
            "RUNTIME_EXEC_SCOPE_MISMATCH",
        )
        _require(
            permitted.is_file() and permitted.resolve(strict=True) == permitted,
            "RUNTIME_EXEC_SCOPE_MISMATCH",
        )
        # Do not widen existing production scope. All worker actions through this
        # bootstrap are GET-only; the normal archive wrapper supplies its own args.
        if args.role == "get":
            _require(
                args.expected_pin_sha256 is not None
                and len(command) == 6
                and command[2] == "--config"
                and Path(command[3]).is_absolute()
                and command[4:] == ["--get-only", "run"],
                "RUNTIME_GET_ONLY_REQUIRED",
            )
        # Ignore inherited interpreter injection while preserving application
        # environment and established credential handling.
        for name in tuple(os.environ):
            if name.startswith("PYTHON") and name != "PYTHON_DOTENV_DISABLED":
                del os.environ[name]
        os.environ["PYTHONNOUSERSITE"] = "1"
        os.environ["PYTHON_DOTENV_DISABLED"] = "1"
        derived = str(binding.executable)
        os.execv(derived, [derived, "-B", *command[1:]])
    except (RuntimeHold, OSError) as error:
        reason = (
            str(error) if isinstance(error, RuntimeHold) else "RUNTIME_EXEC_UNAVAILABLE"
        )
        print(json.dumps({"state": "HELD", "reason": reason}), file=sys.stderr)
        return 2
    return 2  # exec does not return; retained for non-POSIX test doubles.


if __name__ == "__main__":
    raise SystemExit(main())
