"""Synthetic fixture coverage; never execute or provision a real runtime."""

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS bootstrap")


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    key = "test_sdm_local_runtime_candidate"
    spec = importlib.util.spec_from_file_location(key, ROOT / "scripts/sdm_local_runtime.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, key, mod)
    spec.loader.exec_module(mod)
    return mod


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def sealed(tmp_path: Path) -> tuple[Path, Path, Path]:
    home = (tmp_path / "owner").resolve()
    version = "3.12.9"
    base_bytes = b"fictitious base executable"
    artifact = b"fictitious runtime artifact"
    locked = b"fictitious uv lock"
    release = home / (
        ".local/share/canvas-authoring/pinned-runtimes/"
        f"cpython-{version}-macos-arm64-{digest(base_bytes)}"
    )
    base = release / "python/bin/python3.12"
    base.parent.mkdir(parents=True)
    base.write_bytes(base_bytes)
    base.chmod(0o700)
    (release / "release-artifact.tar.gz").write_bytes(artifact)
    project = home / "project"
    project.mkdir()
    (project / "uv.lock").write_bytes(locked)
    venv = project / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin/python").symlink_to(base)
    (venv / "pyvenv.cfg").write_text(
        f"version_info = {version}\nhome = {base.parent}\n"
        "include-system-site-packages = false\n",
        encoding="utf-8",
    )
    pin = home / "pin.json"
    pin.write_text(
        json.dumps(
            {
                "schema": 1,
                "role": "get",
                "source": str(project),
                "version": version,
                "platform": "macos-arm64",
                "provenance": "python-build-standalone",
                "python_sha256": digest(base_bytes),
                "artifact_sha256": digest(artifact),
                "lock_sha256": digest(locked),
            }
        ),
        encoding="utf-8",
    )
    pin.chmod(0o600)
    return home, project, pin


def test_exact_bound_get_pin(runtime: ModuleType, sealed: tuple[Path, Path, Path]) -> None:
    home, project, pin = sealed
    result = runtime.read_runtime(pin, project, "get", home=home)
    assert result.executable == project / ".venv/bin/python"
    assert result.pin_sha256 == digest(pin.read_bytes())
    args = runtime.get_program_arguments(
        project, project / "config.json", pin, result.pin_sha256
    )
    assert args[-2:] == ["--get-only", "run"]


def test_configuration_drift_holds(
    runtime: ModuleType, sealed: tuple[Path, Path, Path]
) -> None:
    home, project, pin = sealed
    (project / "uv.lock").write_bytes(b"different fixture")
    with pytest.raises(runtime.RuntimeHold, match="RUNTIME_LOCK_DIGEST_MISMATCH"):
        runtime.read_runtime(pin, project, "get", home=home)


def test_world_readable_pin_holds(
    runtime: ModuleType, sealed: tuple[Path, Path, Path]
) -> None:
    home, project, pin = sealed
    pin.chmod(0o644)
    with pytest.raises(runtime.RuntimeHold, match="RUNTIME_FILE_UNSAFE"):
        runtime.read_runtime(pin, project, "get", home=home)


def test_verify_entrypoint(
    runtime: ModuleType,
    sealed: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home, project, pin = sealed
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sdm_local_runtime.py",
            "verify",
            "--source",
            os.fspath(project),
            "--pin",
            os.fspath(pin),
            "--role",
            "get",
        ],
    )
    assert runtime.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["state"] == "RUNTIME_VERIFIED"
    assert os.fspath(project) not in str(report)
