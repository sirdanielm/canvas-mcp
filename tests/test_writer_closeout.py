"""Exercise the offline closeout command with a disposable writer installation."""

import hashlib
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

CHECK = Path(__file__).parents[1] / "scripts/check_writer_closeout.py"
pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="Mac writer uses POSIX file ownership"
)


@pytest.fixture
def installation(tmp_path: Path) -> Path:
    release = tmp_path / "private-release"
    (release / "scripts").mkdir(parents=True)
    (release / "src").mkdir()
    launcher = release / "scripts/launcher.py"
    launcher.write_text(
        "raise RuntimeError('writer must never launch')", encoding="utf-8"
    )
    (release / "src/helper.py").write_text("v = 1", encoding="utf-8")
    binding = release / "scope.private.json"
    binding.write_text("private-operator-value", encoding="utf-8")
    binding.chmod(0o600)
    interp = tmp_path / "python"
    interp.write_bytes(b"fake interpreter that cannot be executed")
    interp.chmod(0o700)
    skill = tmp_path / "skill"
    (skill / "scripts").mkdir(parents=True)
    (skill / "scripts/profile.py").write_text(
        "raise RuntimeError('do not execute')", encoding="utf-8"
    )
    profile = {
        "interpreter": str(interp),
        "interpreter_sha256": hashlib.sha256(interp.read_bytes()).hexdigest(),
        "attempted": {
            "checkout": str(release),
            "launcher": "scripts/launcher.py",
            "pins": {
                name: hashlib.sha256((release / name).read_bytes()).hexdigest()
                for name in ("scripts/launcher.py", "scope.private.json")
            },
        },
    }
    (skill / "profiles.json").write_text(json.dumps(profile), encoding="utf-8")
    (tmp_path / "config.toml").write_text(
        f'[mcp_servers.canvas-writer]\ncommand = "{interp}"\n'
        f'args = ["-I","-B","{launcher}"]\n'
        '[mcp_servers.canvas-writer.env]\nCANVAS_WRITER_ENABLED = "true"\n'
        'OTHER_SETTING = "private-operator-value"\n',
        encoding="utf-8",
    )
    return tmp_path


def run(root: Path, action: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(CHECK),
            action,
            str(root / "baseline"),
            "--config",
            str(root / "config.toml"),
            "--skill",
            str(root / "skill"),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )


def test_unchanged_unrelated_changes_and_private_nonoverwriting_baseline(
    installation: Path,
) -> None:
    root = installation
    assert run(root, "snapshot").returncode == 0
    baseline = root / "baseline"
    assert baseline.stat().st_mode & 0o777 == 0o600
    saved = baseline.read_text(encoding="utf-8")
    assert str(root) not in saved and "private-operator-value" not in saved
    assert run(root, "snapshot").returncode != 0
    assert baseline.read_text(encoding="utf-8") == saved
    with (root / "config.toml").open("a", encoding="utf-8") as config:
        config.write('[mcp_servers.other]\ncommand = "another"\n')
    assert run(root, "verify").returncode == 0


@pytest.mark.parametrize(
    ("relative", "message"),
    [
        ("private-release/src/helper.py", "release_source"),
        ("private-release/src/new.py", "release_source"),
        ("private-release/src/new.pyc", "release_source"),
        ("private-release/src/options.json", "release_source"),
        ("private-release/scope.private.json", "reviewed skill pin"),
        ("skill/scripts/profile.py", "skill_scripts"),
        ("skill/scripts/writer_batch.py", "skill_scripts"),
        ("python", "interpreter pin"),
    ],
)
def test_release_drift_is_reported_without_paths_or_values(
    installation: Path, relative: str, message: str
) -> None:
    assert run(installation, "snapshot").returncode == 0
    (installation / relative).write_text("private-new-value", encoding="utf-8")
    result = run(installation, "verify")
    assert result.returncode != 0 and message in result.stderr
    assert (
        str(installation) not in result.stderr
        and "private-new-value" not in result.stderr
    )


def test_private_pin_permissions_affect_runtime_eligibility(installation: Path) -> None:
    assert run(installation, "snapshot").returncode == 0
    (installation / "private-release/scope.private.json").chmod(0o644)
    assert "permissions changed" in run(installation, "verify").stderr


def test_existing_batch_helper_modification_and_removal(installation: Path) -> None:
    helper = installation / "skill/scripts/writer_batch.py"
    helper.write_bytes(b"original helper")
    assert run(installation, "snapshot").returncode == 0
    helper.write_bytes(b"changed helper")
    assert "skill_scripts" in run(installation, "verify").stderr
    helper.unlink()
    assert "skill_scripts" in run(installation, "verify").stderr


def test_special_files_and_linked_baselines_are_held(installation: Path) -> None:
    assert run(installation, "snapshot").returncode == 0
    fifo = installation / "private-release/src/pipe"
    os.mkfifo(fifo)
    assert "unexpected installation file type" in run(installation, "verify").stderr
    fifo.unlink()
    (installation / "linked-baseline").hardlink_to(installation / "baseline")
    assert "single owner-only" in run(installation, "verify").stderr


def test_registration_repoint_enablement_and_unreadable_evidence(
    installation: Path,
) -> None:
    root = installation
    assert run(root, "snapshot").returncode == 0
    config = root / "config.toml"
    original = config.read_text(encoding="utf-8")
    config.write_text(
        original.replace("scripts/launcher.py", "scripts/old.py"), encoding="utf-8"
    )
    assert "disagree" in run(root, "verify").stderr
    config.write_text(original.replace('"true"', '"false"'), encoding="utf-8")
    assert "registration" in run(root, "verify").stderr
    config.write_text(original, encoding="utf-8")
    (root / "baseline").write_text("bad json: private-operator-value", encoding="utf-8")
    result = run(root, "verify")
    assert result.returncode != 0 and "private-operator-value" not in result.stderr


@pytest.mark.parametrize("relative", ["config.toml", "skill/profiles.json"])
def test_configuration_inputs_must_be_regular_files(
    installation: Path, relative: str
) -> None:
    path = installation / relative
    path.unlink()
    os.mkfifo(path)
    result = run(installation, "snapshot")
    assert result.returncode != 0 and "HOLD:" in result.stderr
    assert str(installation) not in result.stderr
    assert not (installation / "baseline").exists()


def test_registered_input_links_and_private_receipt_link_policy(
    installation: Path,
) -> None:
    for relative in ("config.toml", "skill/profiles.json", "python"):
        path = installation / relative
        target = path.with_suffix(".target")
        path.rename(target)
        path.symlink_to(target)
    assert run(installation, "snapshot").returncode == 0
    assert run(installation, "verify").returncode == 0
    receipt = installation / "baseline"
    target = receipt.with_suffix(".saved")
    receipt.rename(target)
    receipt.symlink_to(target)
    result = run(installation, "verify")
    assert result.returncode != 0 and "single owner-only" in result.stderr


def test_private_pin_inside_scanned_source_checks_ownership_policy(
    installation: Path,
) -> None:
    release = installation / "private-release"
    binding = release / "src/scope.private.json"
    (release / "scope.private.json").rename(binding)
    profiles = installation / "skill/profiles.json"
    content = json.loads(profiles.read_bytes())
    pins = content["attempted"]["pins"]
    pins["src/scope.private.json"] = pins.pop("scope.private.json")
    profiles.write_text(json.dumps(content), encoding="utf-8")
    assert run(installation, "snapshot").returncode == 0
    binding.chmod(0o644)
    result = run(installation, "verify")
    assert result.returncode != 0 and "permissions changed" in result.stderr


def test_input_replaced_during_observation_is_held(tmp_path: Path) -> None:
    checker = runpy.run_path(str(CHECK))
    original = tmp_path / "input.json"
    replacement = tmp_path / "updated.json"
    original.write_bytes(b"old")
    replacement.write_bytes(b"new")
    with pytest.raises(checker["Hold"], match="input changed during observation"):
        with checker["regular_input"](original, reason="invalid input") as stream:
            assert stream.read() == b"old"
            replacement.replace(original)
