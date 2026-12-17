"""Admit a reviewed, owner-controlled macOS GET or archive installation.

The role launcher authenticates this bootstrap with the system interpreter.
Provision only measures an isolated candidate. An operator must review that
candidate and install its digest separately before verify or exec can admit it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

_SHA = re.compile(r"[0-9a-f]{64}")
_VERSION = re.compile(r"3\.(?:1[1-4])\.\d{1,3}")
_ENTRY = {
    "get": "scripts/sdm_gradebook_worker.py",
    "archive": "local_gradebooks/canvas_archive/tools/refresh_workflow.py",
}
_BOOTSTRAP = "scripts/sdm_macos_role_runtime.py"
_LAUNCHER = "scripts/sdm_macos_role_launcher.py"
_LIBRARY = "local_gradebooks/canvas-library/index/library.py"
_PIN_KEYS = {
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
# Unsupported platforms can still reach the explicit admission hold in main.
_POSIX_FLAGS = all(
    hasattr(os, flag) for flag in ("O_NONBLOCK", "O_NOFOLLOW", "O_DIRECTORY")
)
_FILE_FLAGS = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
_DIR_FLAGS = _FILE_FLAGS | getattr(os, "O_DIRECTORY", 0)
_SMALL = 128 * 1024


class RuntimeHold(RuntimeError):
    """Aggregate, path-free error suitable for a private operational launcher."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise RuntimeHold(reason)


def encoded(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def object_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, item in pairs:
        require(key not in value, "RUNTIME_DUPLICATE_KEY")
        value[key] = item
    return value


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def identity(info: os.stat_result) -> tuple[int, ...]:
    # Reading can change atime. The other metadata must be stable.
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_nlink,
        info.st_uid,
        info.st_gid,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def safe_mode(info: os.stat_result, *, private: bool = False) -> None:
    require(
        info.st_uid == os.getuid() and not info.st_mode & (0o077 if private else 0o022),
        "RUNTIME_OWNERSHIP_OR_MODE_UNSAFE",
    )


def physical(path: Path) -> None:
    require(
        path.is_absolute() and path.resolve(strict=True) == path, "RUNTIME_PATH_UNSAFE"
    )
    # Ancestors can be system-owned. A sticky system temporary root protects
    # owner-controlled children on macOS and permits isolated development installs.
    for parent in path.parents:
        info = parent.lstat()
        require(
            stat.S_ISDIR(info.st_mode)
            and info.st_uid in (0, os.getuid())
            and (
                not info.st_mode & 0o022
                or (info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX))
            ),
            "RUNTIME_PARENT_UNSAFE",
        )


def file_content(
    path: Path,
    *,
    private: bool = False,
    data: bool = False,
    parent_fd: int | None = None,
) -> bytes | str:
    if parent_fd is None:
        physical(path)
    name = path if parent_fd is None else path.name
    fd = os.open(name, _FILE_FLAGS, dir_fd=parent_fd)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        safe_mode(before, private=private)
        require(
            stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "RUNTIME_FILE_UNSAFE"
        )
        require(
            before.st_size <= (_SMALL if data else 512 * 1024 * 1024),
            "RUNTIME_FILE_OVERSIZE",
        )
        hasher = hashlib.sha256()
        count = 0
        chunks: list[bytes] = []
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            count += len(chunk)
            require(count <= before.st_size, "RUNTIME_FILE_CHANGED")
            if data:
                chunks.append(chunk)
            else:
                hasher.update(chunk)
        named = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        require(
            count == before.st_size
            and identity(before) == identity(os.fstat(fd)) == identity(named),
            "RUNTIME_FILE_CHANGED",
        )
        return b"".join(chunks) if data else hasher.hexdigest()


def read_bytes(path: Path, *, private: bool = False) -> bytes:
    value = file_content(path, private=private, data=True)
    assert isinstance(value, bytes)
    return value


def object_at(raw: bytes) -> dict:
    value = json.loads(raw, object_pairs_hook=object_pairs)
    if not isinstance(value, dict):
        raise RuntimeHold("RUNTIME_SCHEMA_UNSUPPORTED")
    return value


def inside(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def check_startup(path: Path, fd: int, roots: tuple[Path, ...]) -> None:
    # site processes these files before running the role and again in children.
    # Admit plain paths into covered trees. Executable .pth and editable
    # installations need a separately designed trust boundary.
    if path.suffix == ".pth":
        content = file_content(path, data=True, parent_fd=fd)
        assert isinstance(content, bytes)
        for line in content.decode("utf-8").splitlines():
            line = line.rstrip()
            if line and not line.startswith("#"):
                require(
                    not line.startswith(("import ", "import\t"))
                    and inside((path.parent / line).resolve(strict=True), roots),
                    "RUNTIME_SITE_PATH_UNSUPPORTED",
                )
    elif path.name == "direct_url.json":
        content = file_content(path, data=True, parent_fd=fd)
        assert isinstance(content, bytes)
        info = object_at(content).get("dir_info", {})
        require(
            isinstance(info, dict) and not info.get("editable"),
            "RUNTIME_EDITABLE_UNSUPPORTED",
        )


def tree_seal(
    root: Path,
    link_roots: tuple[Path, ...] = (),
    *,
    only_child: str | None = None,
    archive_tools: bool = False,
) -> str:
    physical(root)
    record = hashlib.sha256()
    entries = 0
    byte_count = 0

    def walk(path: Path, fd: int) -> None:
        nonlocal entries, byte_count
        initial = os.fstat(fd)
        require(stat.S_ISDIR(initial.st_mode), "RUNTIME_DIRECTORY_UNSAFE")
        safe_mode(initial)
        names = sorted(os.listdir(fd))
        if only_child is not None and path == root:
            require(names == [only_child], "RUNTIME_ARCHIVE_CODE_NOT_ISOLATED")
        for name in names:
            child = path / name
            rel = child.relative_to(root).as_posix()
            before = os.stat(name, dir_fd=fd, follow_symlinks=False)
            entries += 1
            require(entries <= 100_000, "RUNTIME_TREE_OVERSIZE")
            require(
                name.split(".", 1)[0] not in ("sitecustomize", "usercustomize")
                and not name.endswith((".egg-link", "._pth")),
                "RUNTIME_STARTUP_HOOK_UNSUPPORTED",
            )
            if archive_tools:
                require(
                    (
                        path == root
                        and (
                            (stat.S_ISDIR(before.st_mode) and name == "__pycache__")
                            or (
                                stat.S_ISREG(before.st_mode)
                                and (
                                    child.suffix in (".py", ".command")
                                    or name == "runtime-imports.json"
                                )
                            )
                        )
                    )
                    or (
                        path == root / "__pycache__"
                        and stat.S_ISREG(before.st_mode)
                        and child.suffix == ".pyc"
                    ),
                    "RUNTIME_ARCHIVE_TOOLS_NOT_ISOLATED",
                )
            payload: str | bytes
            if stat.S_ISLNK(before.st_mode):
                raw_target = os.readlink(name, dir_fd=fd)
                # Only leading parent segments are allowed, and they must stay
                # inside a sealed tree. Normalizing a path via an unchecked
                # intermediate link would make its resolution dependent on it.
                parent = child.parent
                descended = False
                for component in Path(raw_target).parts:
                    if component == "..":
                        parent = parent.parent
                        require(
                            not descended and inside(parent, link_roots),
                            "RUNTIME_LINK_UNSUPPORTED",
                        )
                    else:
                        descended = True
                lexical = Path(os.path.normpath(child.parent / raw_target))
                require(
                    before.st_uid == os.getuid()
                    and bool(link_roots)
                    and not name.endswith((".pth", ".egg-link"))
                    and name != "direct_url.json"
                    and inside(lexical, link_roots)
                    and inside(child.resolve(strict=True), link_roots),
                    "RUNTIME_LINK_UNSUPPORTED",
                )
                payload = raw_target
            elif stat.S_ISDIR(before.st_mode):
                desc = os.open(name, _DIR_FLAGS, dir_fd=fd)
                try:
                    require(
                        identity(before) == identity(os.fstat(desc)),
                        "RUNTIME_DIRECTORY_CHANGED",
                    )
                    walk(child, desc)
                finally:
                    os.close(desc)
                payload = ""
            else:
                require(stat.S_ISREG(before.st_mode), "RUNTIME_FILE_UNSAFE")
                byte_count += before.st_size
                require(byte_count <= 4 * 1024**3, "RUNTIME_TREE_OVERSIZE")
                if link_roots:
                    check_startup(child, fd, link_roots)
                payload = file_content(child, parent_fd=fd)
            record.update(encoded([rel, before.st_mode, payload]))
            require(
                identity(before)
                == identity(os.stat(name, dir_fd=fd, follow_symlinks=False)),
                "RUNTIME_TREE_CHANGED",
            )
        require(
            identity(initial) == identity(os.fstat(fd)), "RUNTIME_DIRECTORY_CHANGED"
        )

    fd = os.open(root, _DIR_FLAGS)
    try:
        initial = os.fstat(fd)
        walk(root, fd)
        require(
            identity(initial) == identity(root.lstat()), "RUNTIME_DIRECTORY_CHANGED"
        )
        record.update(encoded([".", initial.st_mode]))
    finally:
        os.close(fd)
    return record.hexdigest()


@dataclass(frozen=True)
class Installation:
    base: Path
    environment: Path
    executable: Path
    version: str


def installation(source: Path, pin: dict, role: str) -> Installation:
    require(
        type(pin.get("schema")) is int
        and pin["schema"] == 1
        and set(pin) == _PIN_KEYS
        and pin["role"] == role
        and pin["source"] == str(source)
        and pin["platform"] == "macos-arm64"
        and pin["provenance"] == "python-build-standalone",
        "RUNTIME_PIN_UNSUPPORTED_OR_WRONG_ROLE",
    )
    version = pin["version"]
    require(
        isinstance(version, str) and bool(_VERSION.fullmatch(version)),
        "RUNTIME_VERSION_UNSUPPORTED",
    )
    for key in ("python_sha256", "artifact_sha256", "lock_sha256"):
        require(
            isinstance(pin[key], str) and bool(_SHA.fullmatch(pin[key])),
            "RUNTIME_DIGEST_UNSUPPORTED",
        )
    prefix = Path.home() / ".local/share/canvas-authoring/pinned-runtimes"
    release = prefix / f"cpython-{version}-macos-arm64-{pin['python_sha256']}"
    base = release / "python"
    base_python = base / f"bin/python{version.rsplit('.', 1)[0]}"
    require(
        file_content(base_python) == pin["python_sha256"]
        and os.access(base_python, os.X_OK),
        "RUNTIME_EXECUTABLE_DIGEST_MISMATCH",
    )
    require(
        file_content(release / "release-artifact.tar.gz") == pin["artifact_sha256"],
        "RUNTIME_ARTIFACT_DIGEST_MISMATCH",
    )
    require(
        file_content(source / "uv.lock") == pin["lock_sha256"],
        "RUNTIME_LOCK_DIGEST_MISMATCH",
    )
    environment = (
        source / ".venv"
        if role == "get"
        else release / f"archive-{digest(os.fsencode(source))}-{pin['lock_sha256']}"
    )
    executable = environment / "bin/python"
    require(
        executable.is_symlink() and os.readlink(executable) == str(base_python),
        "RUNTIME_VENV_EXECUTABLE_MISMATCH",
    )
    # CPython searches beside the executable before the venv root.
    require(
        not any(
            os.path.lexists(path)
            for path in (
                environment / "bin/pyvenv.cfg",
                base / "bin/pyvenv.cfg",
                base / "pyvenv.cfg",
            )
        ),
        "RUNTIME_VENV_CONFIGURATION_MISMATCH",
    )
    lines = read_bytes(environment / "pyvenv.cfg").decode().splitlines()
    fields = [
        (key.strip().lower(), value.strip())
        for line in lines
        for key, sep, value in [line.partition("=")]
        if sep
    ]
    cfg = dict(fields)
    require(
        len(cfg) == len(fields)
        and cfg.get("home") == str(base_python.parent)
        and cfg.get("version_info") == version
        and cfg.get("include-system-site-packages") == "false",
        "RUNTIME_VENV_CONFIGURATION_MISMATCH",
    )
    return Installation(base, environment, executable, version)


def archive_inputs(source: Path, selection: dict) -> tuple[Path, Path]:
    require(
        set(selection) == {"domain_root", "provenance_helper", "composition_sha256"}
        and all(isinstance(value, str) for value in selection.values()),
        "RUNTIME_ARCHIVE_INPUTS_REQUIRED",
    )
    domain = Path(selection["domain_root"])
    helper = Path(selection["provenance_helper"])
    entry = source / _ENTRY["archive"]
    raw = read_bytes(entry.with_name("runtime-imports.json"))
    require(
        digest(raw) == selection["composition_sha256"],
        "RUNTIME_ARCHIVE_COMPOSITION_CHANGED",
    )
    composition = object_at(raw)
    require(
        type(composition.get("schema")) is int
        and composition
        == {
            "schema": 1,
            "domain_root": str(domain),
            "provenance_helper": str(helper),
            "entrypoint_sha256": file_content(entry),
        },
        "RUNTIME_ARCHIVE_COMPOSITION_MISMATCH",
    )
    require(
        helper.name == "capture_member_provenance.py"
        and domain.is_absolute()
        and helper.is_absolute()
        and not inside(domain, (source,))
        and not inside(source, (domain,))
        and (domain / "localgrass/__init__.py").is_file(),
        "RUNTIME_ARCHIVE_INPUTS_UNSAFE",
    )
    return domain, helper


def measure(args: argparse.Namespace, selection: dict) -> tuple[bytes, Installation]:
    source = args.source
    physical(source)
    safe_mode(source.lstat())
    require(
        Path(__file__).absolute() == source / _BOOTSTRAP,
        "RUNTIME_BOOTSTRAP_SOURCE_MISMATCH",
    )
    raw = read_bytes(args.pin, private=True)
    require(digest(raw) == args.expected_pin_sha256, "RUNTIME_PIN_CHANGED")
    pin = object_at(raw)
    install = installation(source, pin, args.role)
    roots: tuple[Path, ...] = (source, install.base.parent)
    if args.role == "archive":
        domain, helper = archive_inputs(source, selection)
        require(
            not inside(helper.parent, roots + (domain,))
            and not inside(domain, roots + (helper.parent,)),
            "RUNTIME_ARCHIVE_INPUTS_UNSAFE",
        )
        roots += (domain, helper.parent)
    else:
        require(not selection, "RUNTIME_UNEXPECTED_ARCHIVE_INPUTS")
    require(
        not inside(args.release_manifest, roots) and args.release_manifest != args.pin,
        "RUNTIME_MANIFEST_LOCATION_UNSAFE",
    )
    # Explicit fixed-file checks ensure removal of a required input cannot be
    # provisioned as a valid installation, including on a brand new candidate.
    fixed = [_BOOTSTRAP, _LAUNCHER, _ENTRY[args.role], "src/canvas_mcp/__init__.py"]
    if args.role == "archive":
        fixed += [
            _LIBRARY,
            "scripts/course_mirror.py",
            "scripts/sdm_canvas_launcher.py",
        ]
    else:
        fixed.append("config/sdm-gradebook-workbooks.json")
    files = {name: file_content(source / name) for name in fixed}
    seals = {
        "base": tree_seal(install.base, (install.base,)),
        "environment": tree_seal(
            install.environment, (install.environment, install.base)
        ),
        "scripts": tree_seal(source / "scripts"),
        "source": tree_seal(source / "src"),
    }
    if args.role == "archive":
        seals["archive_tools"] = tree_seal(
            (source / _ENTRY["archive"]).parent, archive_tools=True
        )
        seals["domain"] = tree_seal(domain, only_child="localgrass")
        # A private spec_from_file_location loader can use a sibling .pyc.
        # A dedicated single-file directory excludes such implicit inputs.
        seals["provenance"] = tree_seal(helper.parent, only_child=helper.name)
    manifest = {
        "schema": 1,
        "role": args.role,
        "source": str(source),
        "pin_sha256": digest(raw),
        "archive": selection,
        "files": files,
        "trees": seals,
    }
    return encoded(manifest), install


def store_candidate(path: Path, data: bytes) -> None:
    physical(path.parent)
    safe_mode(path.parent.lstat(), private=True)
    fd, temporary = tempfile.mkstemp(prefix=".runtime-candidate-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Publish only complete bytes and never replace an existing candidate.
        os.link(temporary, path, follow_symlinks=False)
    finally:
        os.unlink(temporary)
    directory_fd = os.open(path.parent, _DIR_FLAGS)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    require(read_bytes(path, private=True) == data, "RUNTIME_CANDIDATE_READBACK_FAILED")


def execute(
    role: str, source: Path, install: Installation, selection: dict, command: list[str]
) -> None:
    entry = source / _ENTRY[role]
    require(command[:2] == ["--", str(entry)], "RUNTIME_EXEC_SCOPE_MISMATCH")
    if role == "get":
        require(
            len(command) == 6
            and command[2] == "--config"
            and Path(command[3]).is_absolute()
            and ".." not in Path(command[3]).parts
            and command[4:] == ["--get-only", "run"],
            "RUNTIME_GET_ONLY_REQUIRED",
        )
    # CPython 3.11+ honors safe_path for every ordinary Python subprocess.
    # In particular the private library index (which also stores operational
    # data) never becomes an implicit import root when executing library.py.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PYTHON", "DYLD_", "LD_"))
        and key
        not in (
            "__PYVENV_LAUNCHER__",
            "VIRTUAL_ENV",
            "SDM_ARCHIVE_DOMAIN_ROOT",
            "SDM_ARCHIVE_PROVENANCE_HELPER",
        )
    }
    paths = [source / "scripts"]
    if role == "archive":
        paths.insert(0, entry.parent)
        env.update(
            SDM_ARCHIVE_DOMAIN_ROOT=selection["domain_root"],
            SDM_ARCHIVE_PROVENANCE_HELPER=selection["provenance_helper"],
        )
    require(
        all(os.pathsep not in str(path) for path in paths), "RUNTIME_IMPORT_PATH_UNSAFE"
    )
    env.update(
        PYTHONNOUSERSITE="1",
        PYTHONSAFEPATH="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHON_DOTENV_DISABLED="1",
        PYTHONPATH=os.pathsep.join(map(str, paths)),
    )
    program = str(install.executable)
    os.execve(program, [program, "-P", "-B", *command[1:]], env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("provision", "verify", "exec"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--pin", type=Path, required=True)
    parser.add_argument("--role", choices=tuple(_ENTRY), required=True)
    parser.add_argument("--expected-pin-sha256", required=True)
    parser.add_argument("--release-manifest", type=Path, required=True)
    parser.add_argument("--expected-release-sha256")
    parser.add_argument("--archive-domain-root")
    parser.add_argument("--archive-provenance-helper")
    parser.add_argument("--expected-archive-composition-sha256")
    parser.add_argument("--print-install-paths", action="store_true")
    args, command = parser.parse_known_args()
    try:
        require(
            _POSIX_FLAGS and sys.platform == "darwin" and platform.machine() == "arm64",
            "RUNTIME_PLATFORM_UNSUPPORTED",
        )
        require(
            args.release_manifest.is_absolute()
            and ".." not in args.release_manifest.parts,
            "RUNTIME_MANIFEST_LOCATION_UNSAFE",
        )
        require(args.action == "exec" or not command, "RUNTIME_UNEXPECTED_COMMAND")
        require(
            args.action == "verify" or not args.print_install_paths,
            "RUNTIME_UNEXPECTED_OPTION",
        )
        options = (
            args.archive_domain_root,
            args.archive_provenance_helper,
            args.expected_archive_composition_sha256,
        )
        selection: dict = {}
        if args.action == "provision":
            require(
                args.expected_release_sha256 is None,
                "RUNTIME_UNEXPECTED_RELEASE_DIGEST",
            )
            if args.role == "archive":
                require(all(options), "RUNTIME_ARCHIVE_INPUTS_REQUIRED")
                selection = {
                    "domain_root": args.archive_domain_root,
                    "provenance_helper": args.archive_provenance_helper,
                    "composition_sha256": args.expected_archive_composition_sha256,
                }
            else:
                require(not any(options), "RUNTIME_UNEXPECTED_ARCHIVE_INPUTS")
        else:
            require(not any(options), "RUNTIME_UNEXPECTED_ARCHIVE_INPUTS")
            require(
                bool(_SHA.fullmatch(args.expected_release_sha256 or "")),
                "RUNTIME_RELEASE_DIGEST_REQUIRED",
            )
            expected = read_bytes(args.release_manifest, private=True)
            require(
                digest(expected) == args.expected_release_sha256,
                "RUNTIME_RELEASE_CHANGED",
            )
            selection = object_at(expected)["archive"]
            require(isinstance(selection, dict), "RUNTIME_SCHEMA_UNSUPPORTED")
        release, install = measure(args, selection)
        if args.action == "provision":
            store_candidate(args.release_manifest, release)
            print(
                json.dumps(
                    {"state": "RELEASE_CANDIDATE", "release_sha256": digest(release)}
                )
            )
            return 0
        require(release == expected, "RUNTIME_INSTALLATION_CHANGED")
        if args.action == "exec":
            execute(args.role, args.source, install, selection, command)
            return 2
        report = {
            "state": "RUNTIME_VERIFIED",
            "release_sha256": digest(release),
            "pin_sha256": args.expected_pin_sha256,
            "version": install.version,
        }
        if args.print_install_paths:
            report.update(
                base_executable=str(install.executable.resolve()),
                project_environment=str(install.environment),
            )
        print(json.dumps(report, sort_keys=True))
        return 0
    except (
        RuntimeHold,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        RuntimeError,
    ) as error:
        reason = (
            str(error)
            if isinstance(error, RuntimeHold)
            else "RUNTIME_INPUT_UNAVAILABLE"
        )
        print(json.dumps({"state": "HELD", "reason": reason}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
