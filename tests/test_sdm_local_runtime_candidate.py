"""Portable POSIX release checks for synthetic macOS GET and archive installations."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import runpy
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = "scripts/sdm_macos_role_runtime.py"
LAUNCHER = "scripts/sdm_macos_role_launcher.py"
GET = "scripts/sdm_gradebook_worker.py"
ARCHIVE = "local_gradebooks/canvas_archive/tools/refresh_workflow.py"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(root: Path, relative: str, data: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@dataclass
class Installation:
    home: Path
    source: Path
    role: str
    pin: Path
    manifest: Path
    domain: Path
    helper: Path
    environment: Path
    dependency: Path
    base_library: Path

    @property
    def composition(self) -> Path:
        return (
            self.source / "local_gradebooks/canvas_archive/tools/runtime-imports.json"
        )

    @property
    def entry(self) -> Path:
        return self.source / (GET if self.role == "get" else ARCHIVE)


@pytest.fixture
def install(tmp_path: Path):
    def build(role: str) -> Installation:
        home = (tmp_path / "fictional-owner").resolve()
        src = home / "release"
        version = "3.12.9"
        base_bytes = b"fixture interpreter for verification only"
        artifact = b"fixture release archive"
        lock = b"fixture lock"
        release = (
            home
            / ".local/share/canvas-authoring/pinned-runtimes"
            / (f"cpython-{version}-macos-arm64-{digest(base_bytes)}")
        )
        base = write(release, "python/bin/python3.12", base_bytes)
        base.chmod(0o700)
        base_library = write(
            release, "python/lib/python3.12/os.py", b"# synthetic standard library\n"
        )
        write(release, "release-artifact.tar.gz", artifact)
        write(src, "uv.lock", lock)
        write(src, "config/sdm-gradebook-workbooks.json", b'{"mode":"fixture"}\n')
        write(src, "src/canvas_mcp/__init__.py", b"# fictional service\n")
        for relative in (BOOTSTRAP, LAUNCHER):
            target = src / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
        for relative in (
            GET,
            ARCHIVE,
            "scripts/course_mirror.py",
            "scripts/sdm_canvas_launcher.py",
            "local_gradebooks/canvas-library/index/library.py",
        ):
            write(src, relative, b"# synthetic role or helper\n")
        domain = home / "reviewed-domain"
        write(domain, "localgrass/__init__.py", b"# synthetic domain package\n")
        helper = write(
            home, "helpers/capture_member_provenance.py", b"# synthetic helper\n"
        )
        write(
            src,
            "local_gradebooks/canvas_archive/tools/runtime-imports.json",
            json.dumps(
                {
                    "schema": 1,
                    "domain_root": str(domain),
                    "provenance_helper": str(helper),
                    "entrypoint_sha256": digest((src / ARCHIVE).read_bytes()),
                }
            ).encode(),
        )
        venv = (
            src / ".venv"
            if role == "get"
            else release / (f"archive-{digest(os.fsencode(src))}-{digest(lock)}")
        )
        (venv / "bin").mkdir(parents=True)
        (venv / "bin/python").symlink_to(base)
        write(
            venv,
            "pyvenv.cfg",
            (
                f"version_info = {version}\nhome = {base.parent}\ninclude-system-site-packages = false\n"
            ).encode(),
        )
        dependency = write(
            venv, "lib/python3.12/site-packages/example.py", b"VALUE = 1\n"
        )
        pin = write(
            home,
            "private/pin.json",
            json.dumps(
                {
                    "schema": 1,
                    "role": role,
                    "source": str(src),
                    "version": version,
                    "platform": "macos-arm64",
                    "provenance": "python-build-standalone",
                    "python_sha256": digest(base_bytes),
                    "artifact_sha256": digest(artifact),
                    "lock_sha256": digest(lock),
                }
            ).encode(),
        )
        pin.chmod(0o600)
        pin.parent.chmod(0o700)
        return Installation(
            home,
            src,
            role,
            pin,
            pin.parent / "release.json",
            domain,
            helper,
            venv,
            dependency,
            base_library,
        )

    return build


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    if os.name != "posix":
        pytest.skip("POSIX ownership and no-follow file checks")

    def invoke(
        fixture: Installation,
        action: str,
        *,
        expected_release: str | None = None,
        expected_pin: str | None = None,
        include_pin: bool = True,
        tail: tuple[str, ...] = (),
        caller_env: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        script = fixture.source / BOOTSTRAP
        args = [
            str(script),
            action,
            "--source",
            str(fixture.source),
            "--pin",
            str(fixture.pin),
            "--role",
            fixture.role,
            "--release-manifest",
            str(fixture.manifest),
        ]
        if include_pin:
            args += [
                "--expected-pin-sha256",
                expected_pin or digest(fixture.pin.read_bytes()),
            ]
        if expected_release is not None:
            args += ["--expected-release-sha256", expected_release]
        if action == "provision" and fixture.role == "archive":
            args += [
                "--archive-domain-root",
                str(fixture.domain),
                "--archive-provenance-helper",
                str(fixture.helper),
                "--expected-archive-composition-sha256",
                digest(fixture.composition.read_bytes()),
            ]
        with monkeypatch.context() as scoped:
            # The release bytes and platform identity are synthetic; the host still performs
            # its real POSIX ownership, mode, descriptor, symlink and digest checks.
            scoped.setattr(
                os, "environ", {"HOME": str(fixture.home), **(caller_env or {})}
            )
            scoped.setattr(sys, "platform", "darwin")
            scoped.setattr(platform, "machine", lambda: "arm64")
            scoped.setattr(sys, "argv", args + list(tail))
            with pytest.raises(SystemExit) as stopped:
                runpy.run_path(str(script), run_name="__main__")
        captured = capsys.readouterr()
        text = (captured.out + captured.err).strip()
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            result = {"diagnostic": text}
        return int(stopped.value.code), result

    return invoke


def provision(cli, fixture: Installation) -> str:
    code, out = cli(fixture, "provision")
    assert (code, out.get("state")) == (0, "RELEASE_CANDIDATE"), out
    seal = digest(fixture.manifest.read_bytes())
    assert out["release_sha256"] == seal
    return seal


@pytest.mark.parametrize("role", ["get", "archive"])
def test_provision_then_verify_reviewed_release(install, cli, role):
    fixture = install(role)
    seal = provision(cli, fixture)
    code, report = cli(fixture, "verify", expected_release=seal)
    assert (code, report.get("state")) == (0, "RUNTIME_VERIFIED"), report
    assert str(fixture.home) not in json.dumps(report)
    assert cli(fixture, "provision")[0] != 0
    assert digest(fixture.manifest.read_bytes()) == seal


@pytest.mark.parametrize("role", ["get", "archive"])
@pytest.mark.parametrize(
    "changed", ["entry", "dependency", "base_library", "source", "lock"]
)
def test_role_and_dependencies_require_the_same_reviewed_bytes(
    install, cli, role, changed
):
    fixture = install(role)
    seal = provision(cli, fixture)
    target = {
        "entry": fixture.entry,
        "dependency": fixture.dependency,
        "base_library": fixture.base_library,
        "source": fixture.source / "src/canvas_mcp/__init__.py",
        "lock": fixture.source / "uv.lock",
    }[changed]
    target.write_bytes(target.read_bytes() + b"# updated fixture\n")
    assert cli(fixture, "verify", expected_release=seal)[0] != 0


@pytest.mark.parametrize("role", ["get", "archive"])
def test_missing_role_prevents_provision(install, cli, role):
    fixture = install(role)
    fixture.entry.unlink()
    assert cli(fixture, "provision")[0] != 0
    assert not fixture.manifest.exists()


@pytest.mark.parametrize(
    "changed", ["domain", "provenance", "library", "mirror", "composition"]
)
def test_archive_uses_reviewed_helper_contents(install, cli, changed):
    fixture = install("archive")
    seal = provision(cli, fixture)
    target = {
        "domain": fixture.domain / "localgrass/__init__.py",
        "provenance": fixture.helper,
        "library": fixture.source / "local_gradebooks/canvas-library/index/library.py",
        "mirror": fixture.source / "scripts/course_mirror.py",
        "composition": fixture.composition,
    }[changed]
    target.write_bytes(target.read_bytes() + b"# changed fixture helper\n")
    assert cli(fixture, "verify", expected_release=seal)[0] != 0


@pytest.mark.parametrize("role", ["get", "archive"])
def test_execution_requires_reviewed_inputs(install, cli, role):
    fixture = install(role)
    seal = provision(cli, fixture)
    assert cli(fixture, "verify", expected_release="0" * 64)[0] != 0
    assert cli(fixture, "verify", expected_release=seal, expected_pin="0" * 64)[0] != 0
    assert cli(fixture, "exec", tail=("--", str(fixture.entry)))[0] != 0
    fixture.pin.chmod(0o644)
    assert cli(fixture, "verify", expected_release=seal)[0] != 0


def test_changed_archive_declaration_cannot_describe_a_different_helper(install, cli):
    fixture = install("archive")
    declaration = json.loads(fixture.composition.read_bytes())
    declaration["provenance_helper"] = str(fixture.home / "unselected-helper.py")
    fixture.composition.write_text(json.dumps(declaration), encoding="utf-8")
    assert cli(fixture, "provision")[0] != 0
    assert not fixture.manifest.exists()


@pytest.mark.parametrize("role", ["get", "archive"])
def test_new_importable_module_requires_a_new_review(install, cli, role):
    fixture = install(role)
    seal = provision(cli, fixture)
    fixture.dependency.with_name("new_fixture_module.py").write_text(
        "VALUE = 2\n", encoding="utf-8"
    )
    assert cli(fixture, "verify", expected_release=seal)[0] != 0


@pytest.mark.parametrize("role", ["get", "archive"])
def test_exec_dispatches_the_verified_role(install, cli, role, monkeypatch):
    fixture = install(role)
    seal = provision(cli, fixture)
    arguments = (
        ["--config", str(fixture.home / "fixture-config.json"), "--get-only", "run"]
        if role == "get"
        else ["--verify-existing", str(fixture.home / "fixture-capture")]
    )
    tail = ("--", str(fixture.entry), *arguments)
    caller_env = {
        "PYTHONPATH": "unused-parent-path",
        "VIRTUAL_ENV": "unused-parent-venv",
        "SDM_ARCHIVE_DOMAIN_ROOT": "unused-parent-domain",
        "SDM_ARCHIVE_PROVENANCE_HELPER": "unused-parent-helper",
    }
    dispatched = []

    def capture_exec(program, argv, env):
        expected_program = str(fixture.environment / "bin/python")
        assert program == expected_program
        assert argv == [expected_program, "-P", "-B", str(fixture.entry), *arguments]
        assert env["PYTHONNOUSERSITE"] == env["PYTHONSAFEPATH"] == "1"
        assert env["PYTHONDONTWRITEBYTECODE"] == env["PYTHON_DOTENV_DISABLED"] == "1"
        assert "VIRTUAL_ENV" not in env
        expected_path = [str(fixture.source / "scripts")]
        if role == "archive":
            expected_path.insert(0, str(fixture.entry.parent))
            assert env["SDM_ARCHIVE_DOMAIN_ROOT"] == str(fixture.domain)
            assert env["SDM_ARCHIVE_PROVENANCE_HELPER"] == str(fixture.helper)
        else:
            assert "SDM_ARCHIVE_DOMAIN_ROOT" not in env
            assert "SDM_ARCHIVE_PROVENANCE_HELPER" not in env
        assert env["PYTHONPATH"].split(os.pathsep) == expected_path
        dispatched.append(program)
        raise SystemExit(0)

    monkeypatch.setattr(os, "execve", capture_exec)
    assert (
        cli(fixture, "exec", expected_release=seal, include_pin=False, tail=tail)[0]
        != 0
    )
    assert not dispatched
    assert (
        cli(fixture, "exec", expected_release=seal, tail=tail, caller_env=caller_env)[0]
        == 0
    )
    assert len(dispatched) == 1


@pytest.mark.parametrize("condition", ["changed", "absent"])
def test_get_workbook_binding_is_part_of_the_release(install, cli, condition):
    fixture = install("get")
    bindings = fixture.source / "config/sdm-gradebook-workbooks.json"
    if condition == "absent":
        bindings.unlink()
        assert cli(fixture, "provision")[0] != 0
        assert not fixture.manifest.exists()
    else:
        seal = provision(cli, fixture)
        bindings.write_text('{"mode":"updated-fixture"}', encoding="utf-8")
        assert cli(fixture, "verify", expected_release=seal)[0] != 0
