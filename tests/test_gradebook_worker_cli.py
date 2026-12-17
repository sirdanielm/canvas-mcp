"""Worker CLI lifecycle checks with injected local collaborators only."""

import asyncio
import hashlib
import importlib.util
import json
import os
import plistlib
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from canvas_mcp.gradebook.client import GradebookError
from canvas_mcp.gradebook.worker import RefreshJournal

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "gradebook_worker_cli_under_test", ROOT / "scripts/sdm_gradebook_worker.py"
)
cli = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cli
spec.loader.exec_module(cli)


@pytest.fixture
def configured(tmp_path):
    path = tmp_path / "worker.json"
    cli.configure(path, state_dir=tmp_path / "state")
    return path


def args(path, *arguments):
    return cli.parser().parse_args(["--config", str(path), *arguments])


def test_worker_factory_limits_only_the_named_reference(monkeypatch, tmp_path):
    captured = {}

    def client(workbook, credential_path, **kwargs):
        captured.update(workbook=workbook, credential_path=credential_path, **kwargs)
        return captured

    monkeypatch.setattr(cli, "GoogleSheets", client)
    config = {
        "credential_path": str(tmp_path / "fictional.json"),
        "profile": "gradebook",
    }
    result = cli.google_client(
        config, {"core": {"spreadsheet_id": "fictional_workbook"}}
    )
    assert result["workbook"] == "fictional_workbook"
    assert result["credential_path"] == tmp_path / "fictional.json"
    assert result["profile"] == "gradebook"
    assert result["sheet_cell_limits"] == {"Unit1 LI Records": 58_000}
    assert set(result) == {
        "workbook",
        "credential_path",
        "profile",
        "sheet_cell_limits",
        "max_chunk_cells",
        "read_interval_seconds",
    }
    assert result["max_chunk_cells"] == 100_000
    assert result["read_interval_seconds"] == 5.0


def test_configure_stable_id_private_modes_and_no_start(configured):
    before = configured.read_bytes()
    result = cli.configure(configured)
    assert result == {"state": "CONFIGURED", "existing": True, "started": False}
    assert configured.read_bytes() == before
    assert configured.stat().st_mode & 0o777 == 0o600
    assert cli.load_config(configured)["poll_seconds"] == 30


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": True},
        {"schema_version": 1.0},
        {"profile": "tf"},
        {"instance_id": "bad"},
        {"poll_seconds": 1},
        {"poll_seconds": True},
        {"credential_path": "relative.json"},
        {"extra": "unsupported"},
    ],
)
def test_config_rejects_unsafe_or_unknown_fields(configured, changes):
    value = json.loads(configured.read_text(encoding="utf-8"))
    value.update(changes)
    configured.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(GradebookError):
        cli.load_config(configured)


async def test_status_is_local_and_does_not_open_google(configured, monkeypatch):
    monkeypatch.setattr(
        cli, "google_client", lambda *_: pytest.fail("no Google access")
    )
    result = await cli.execute(args(configured, "status"))
    assert result["unresolved"] == 0 and result["worker_running"] == "unverified"
    assert result["state"] == "NO_LOCAL_HOLDS"
    assert not Path(cli.load_config(configured)["state_dir"]).exists()


async def test_diagnostics_does_not_open_clients_or_initialize_state(
    configured, monkeypatch
):
    def forbidden(*_):
        pytest.fail("diagnostics must only read existing local files")

    for name in ("google_client", "canvas_client", "Store"):
        monkeypatch.setattr(cli, name, forbidden)
    state = Path(cli.load_config(configured)["state_dir"])
    assert not state.exists()
    result = await cli.execute(args(configured, "diagnostics"))
    assert result["unresolved"] == 0 and result["ready"] is False
    assert not state.exists()


@pytest.mark.parametrize(
    "phases,expected",
    [
        ([phase], "IN_PROGRESS")
        for phase in ("CLAIMING", "CLAIMED", "PREPARED", "SENDING", "VERIFYING")
    ]
    + [
        (["HELD"], "HELD"),
        (["UNCERTAIN"], "UNCERTAIN"),
        (["CLAIMED", "PREPARED"], "IN_PROGRESS"),
        (["CLAIMED", "HELD"], "HELD"),
        (["VERIFYING", "UNCERTAIN"], "UNCERTAIN"),
        (["HELD", "UNCERTAIN"], "UNCERTAIN"),
        (["UNKNOWN_PHASE"], "HELD"),
    ],
)
def test_status_reads_real_journal_states(configured, phases, expected):
    config, bound = cli.load_config(configured), cli.bindings()
    workbook = bound["core"]["spreadsheet_id"]
    journal = RefreshJournal(cli.Store(Path(config["state_dir"])).root, workbook)
    with journal.connect() as db:
        for i, phase in enumerate(phases):
            rid = f"00000000-0000-4000-8000-{i:012d}"
            db.execute(
                "INSERT INTO operations VALUES (?, ?, ?, ?, ?)",
                (rid, workbook, phase, "{}", "2026-01-01T00:00:00Z"),
            )
    result = cli.local_status(config, bound)
    assert result["state"] == expected
    assert result["unresolved"] == len(phases)
    assert result["worker_running"] == "unverified"
    assert result["source"] == "local_journal"
    if "UNKNOWN_PHASE" in phases:
        assert result["states"] == {"UNKNOWN": 1}


def test_status_reads_existing_journal_without_store_or_permission_writes(
    configured, monkeypatch
):
    rid = "00000000-0000-4000-8000-000000000001"
    config, bound = cli.load_config(configured), cli.bindings()
    journal = RefreshJournal(
        cli.Store(Path(config["state_dir"])).root, bound["core"]["spreadsheet_id"]
    )
    journal.create({"id": rid}, 1)
    journal.update(rid, "CLAIMED")
    before = journal.path.read_bytes()

    def forbidden(*_args, **_kwargs):
        pytest.fail("status must not initialize or change the journal")

    monkeypatch.setattr(cli, "Store", forbidden)
    monkeypatch.setattr(os, "chmod", forbidden)
    result = cli.local_status(config, bound)
    assert result == {
        "state": "IN_PROGRESS",
        "unresolved": 1,
        "states": {"CLAIMED": 1},
        "source": "local_journal",
        "worker_running": "unverified",
    }
    assert cli.local_status(config, bound, rid)["state"] == "CLAIMED"
    assert journal.path.read_bytes() == before


def test_status_does_not_hide_an_invalid_unresolved_request(configured):
    config, bound = cli.load_config(configured), cli.bindings()
    workbook = bound["core"]["spreadsheet_id"]
    journal = RefreshJournal(cli.Store(Path(config["state_dir"])).root, workbook)
    with journal.connect() as db:
        db.execute(
            "INSERT INTO operations VALUES (?, ?, ?, ?, ?)",
            ("invalid", workbook, "UNCERTAIN", "{}", "2026-01-01T00:00:00Z"),
        )
    with pytest.raises(ValueError, match="invalid request ID"):
        cli.local_status(config, bound)


@pytest.mark.parametrize("phase", ["HELD", "UNCERTAIN"])
def test_status_exposes_owned_safe_failure_reason_only(configured, phase):
    rid = "00000000-0000-4000-8000-000000000001"
    config, bound = cli.load_config(configured), cli.bindings()
    journal = RefreshJournal(
        cli.Store(Path(config["state_dir"])).root, bound["core"]["spreadsheet_id"]
    )
    journal.create({"id": rid}, 1)
    if phase == "UNCERTAIN":
        for state in ("CLAIMED", "PREPARED", "SENDING"):
            journal.update(rid, state)
    journal.update(
        rid,
        phase,
        failure_reason="Trusted baseline course or origin differs.",
        other_private_payload="not-output",
    )
    result = cli.local_status(config, bound, rid)
    assert result["failure_reason"] == "Trusted baseline course or origin differs."
    assert "not-output" not in json.dumps(result)


@pytest.mark.parametrize("phase", ["VERIFYING", "VERIFIED"])
def test_status_hides_historical_failure_without_changing_journal(configured, phase):
    rid = "00000000-0000-4000-8000-000000000001"
    config, bound = cli.load_config(configured), cli.bindings()
    journal = RefreshJournal(
        cli.Store(Path(config["state_dir"])).root, bound["core"]["spreadsheet_id"]
    )
    journal.create({"id": rid}, 1)
    for state in ("CLAIMED", "PREPARED", "SENDING"):
        journal.update(rid, state)
    journal.update(
        rid, "UNCERTAIN", failure_reason="Earlier native verification failed."
    )
    journal.update(rid, "VERIFYING")
    if phase == "VERIFIED":
        journal.update(rid, "VERIFIED", receipt_id="fictional-receipt")
    before = journal.get(rid)

    result = cli.local_status(config, bound, rid)

    assert result == {"state": phase, "request_id": rid, "source": "local_journal"}
    assert journal.get(rid) == before
    assert before["payload"]["failure_reason"] == "Earlier native verification failed."


async def test_release_requires_confirmation_before_connections(
    configured, monkeypatch
):
    monkeypatch.setattr(
        cli, "google_client", lambda *_: pytest.fail("no Google access")
    )
    with pytest.raises(GradebookError, match="--confirm"):
        await cli.execute(
            args(configured, "release-held", "00000000-0000-4000-8000-000000000001")
        )


async def test_doctor_reads_native_and_local_baselines_without_canvas(monkeypatch):
    viewed = []
    bound = cli.bindings()
    views = {course: {"_Sync": {"B2": course}} for course in cli.COURSES}
    snapshots = {
        course: {
            "course_id": cid,
            "origin": cli.ORIGIN,
            "students": [{}, {}],
            "assignments": [{}],
        }
        for course, cid in cli.COURSES.items()
    }

    class Google:
        async def read_workbook(self):
            viewed.append("read")
            return {}

    monkeypatch.setattr(cli, "validate_workbook", lambda raw, bindings: views)
    monkeypatch.setattr(cli, "edits_from_cells", lambda cells, baseline: {"edits": []})
    result = await cli.doctor(
        Google(), SimpleNamespace(load=lambda kind, key: snapshots[key]), bound
    )
    assert viewed == ["read"]
    assert result["state"] == "READY" and result["sheets_writes"] == 0
    assert result["summary"]["core"]["students"] == 2


async def test_reconcile_uses_reconcile_only_without_canvas(configured, monkeypatch):
    called = []

    class Google:
        async def close(self):
            called.append("close")

    class Worker:
        def __init__(self, google, canvas, *rest):
            assert canvas is None

        async def reconcile(self, rid):
            called.append("reconcile")
            return {"state": "UNCERTAIN", "request_id": rid, "retry_writes": False}

    monkeypatch.setattr(cli, "google_client", lambda *_: Google())
    monkeypatch.setattr(cli, "RefreshWorker", Worker)
    monkeypatch.setattr(cli, "canvas_client", lambda: pytest.fail("no Canvas needed"))
    result = await cli.execute(
        args(configured, "reconcile", "00000000-0000-4000-8000-000000000001")
    )
    assert result["retry_writes"] is False and called == ["reconcile", "close"]


async def test_once_runs_doctor_before_step_and_only_heartbeat_when_idle(
    configured, monkeypatch
):
    called = []

    class Client:
        async def close(self):
            called.append("close")

    class Worker:
        def __init__(self, *args):
            pass

        async def step(self):
            called.append("step")
            return {"state": "IDLE"}

        async def heartbeat(self):
            called.append("heartbeat")

    async def check(*args):
        called.append("doctor")
        return {"state": "READY"}

    monkeypatch.setattr(cli, "doctor", check)
    monkeypatch.setattr(cli, "google_client", lambda *_: Client())
    monkeypatch.setattr(cli, "canvas_client", Client)
    monkeypatch.setattr(cli, "RefreshWorker", Worker)
    await cli.execute(args(configured, "once"))
    assert called == ["doctor", "step", "heartbeat", "close", "close"]


async def test_launch_agent_is_template_only_and_follows_doctor(
    configured, monkeypatch
):
    called = []

    class Google:
        async def close(self):
            pass

    async def check(*args):
        called.append("doctor")
        return {"state": "READY"}

    monkeypatch.setattr(cli, "doctor", check)
    monkeypatch.setattr(cli, "google_client", lambda *_: Google())
    output = configured.parent / "agent.plist"
    result = await cli.execute(
        args(configured, "launch-agent", "--output", str(output))
    )
    assert called == ["doctor"] and result["installed"] is False
    saved = plistlib.loads(output.read_bytes())
    assert saved["ProgramArguments"][-1] == "run"
    assert saved["ProgramArguments"][2:4] == ["--config", str(configured)]
    assert output.stat().st_mode & 0o777 == 0o600


async def test_run_error_backoff_is_bounded_and_sanitized(monkeypatch, capsys):
    delays = []

    class Worker:
        async def step(self):
            raise RuntimeError("fictional-private-secret")

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 6:
            raise asyncio.CancelledError

    monkeypatch.setattr(cli.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await cli.run_loop(Worker(), 30)
    assert delays == [30, 60, 120, 240, 300, 300]
    assert "fictional-private-secret" not in capsys.readouterr().out


@pytest.mark.parametrize("during_heartbeat", [False, True])
async def test_transient_journal_busy_is_local_busy_with_normal_polling(
    monkeypatch, capsys, during_heartbeat
):
    from canvas_mcp.gradebook.worker import RefreshJournalBusy

    delays = []

    class Worker:
        async def step(self):
            if not during_heartbeat:
                raise RefreshJournalBusy(
                    "Another local refresh worker owns this workbook."
                )
            return {"state": "IDLE"}

        async def heartbeat(self):
            raise RefreshJournalBusy("Another local refresh worker owns this workbook.")

    async def sleep(delay):
        delays.append(delay)
        if len(delays) == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(cli.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await cli.run_loop(Worker(), 30)
    assert delays == [30, 30, 30]
    messages = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert messages == [
        {"state": "BUSY", "failure_code": "worker_busy", "canvas_writes": 0}
    ]


def test_main_redacts_unexpected_exception(configured, monkeypatch, capsys):
    async def fail(_):
        raise RuntimeError("fictional-private-secret")

    monkeypatch.setattr(cli, "execute", fail)
    assert cli.main(["--config", str(configured), "doctor"]) == 1
    assert "fictional-private-secret" not in capsys.readouterr().err


def test_fresh_import_disables_dotenv_before_canvas_package_load(tmp_path):
    sentinel = tmp_path / "synthetic.env"
    sentinel.write_text(
        "SDM_WORKER_DOTENV_SENTINEL=must_not_load\nCANVAS_API_TOKEN=must_not_load\n",
        encoding="utf-8",
    )
    worker_script = ROOT / "scripts/sdm_gradebook_worker.py"
    # Patch the real dotenv loader before importing the worker in a clean
    # process. Guard the first package import independently of eager/lazy
    # config loading, then exercise the real deferred config path as well.
    # The patched loader can read only this synthetic sentinel file.
    code = f"""
import importlib.util
import os
import sys
import dotenv
original = dotenv.load_dotenv
calls = []
imports = []
class GuardCanvasImport:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('canvas_mcp', 'canvas_mcp.core.config'):
            assert os.environ.get('PYTHON_DOTENV_DISABLED') == '1', 'dotenv disabled after package import'
            imports.append(fullname)
        return None
sys.meta_path.insert(0, GuardCanvasImport())
def guarded(*args, **kwargs):
    assert os.environ.get('PYTHON_DOTENV_DISABLED') == '1', 'dotenv disabled too late'
    calls.append(True)
    return original(dotenv_path={str(sentinel)!r})
dotenv.load_dotenv = guarded
spec = importlib.util.spec_from_file_location('fresh_worker_fixture', {str(worker_script)!r})
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
assert imports and imports[0] == 'canvas_mcp', 'fixture did not guard a fresh package import'
# A lazy package need not load config when importing the worker. Its later
# config import must still reach the guarded real loader with dotenv disabled.
from canvas_mcp.core.config import Config
assert 'canvas_mcp.core.config' in imports
assert calls, 'fixture did not exercise the real config dotenv load'
assert 'SDM_WORKER_DOTENV_SENTINEL' not in os.environ
assert 'CANVAS_API_TOKEN' not in os.environ
assert Config().canvas_api_token == ''
print('dotenv import guard verified')
"""
    environment = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "dotenv import guard verified"


async def test_sealed_get_template_contains_reviewed_bootstrap_and_fixed_role(
    configured,
    monkeypatch,
):
    class Google:
        async def close(self):
            pass

    async def ready(*_args, **_kwargs):
        return {"state": "READY"}

    monkeypatch.setattr(cli, "google_client", lambda *_: Google())
    monkeypatch.setattr(cli, "doctor", ready)
    output = configured.parent / "sealed.plist"
    pin = configured.parent / "role.json"
    manifest = configured.parent / "reviewed-release.json"
    result = await cli.execute(
        args(
            configured,
            "--get-only",
            "launch-agent",
            "--output",
            str(output),
            "--runtime-pin",
            str(pin),
            "--runtime-pin-sha256",
            "1" * 64,
            "--runtime-release-manifest",
            str(manifest),
            "--runtime-release-sha256",
            "2" * 64,
            "--runtime-bootstrap-sha256",
            "3" * 64,
        )
    )
    assert result["installed"] is result["started"] is False
    saved = plistlib.loads(output.read_bytes())["ProgramArguments"]
    assert saved[:3] == ["/usr/bin/python3", "-ISB", "-c"]
    assert saved[4:] == [
        str(cli.ROOT / "scripts/sdm_macos_role_runtime.py"),
        "3" * 64,
        "exec",
        "--source",
        str(cli.ROOT),
        "--pin",
        str(pin),
        "--expected-pin-sha256",
        "1" * 64,
        "--release-manifest",
        str(manifest),
        "--expected-release-sha256",
        "2" * 64,
        "--role",
        "get",
        "--",
        str(cli.ROOT / "scripts/sdm_gradebook_worker.py"),
        "--config",
        str(configured),
        "--get-only",
        "run",
    ]


@pytest.mark.parametrize("get_only", [True, False])
async def test_incomplete_or_full_sync_runtime_template_stops_before_doctor(
    configured,
    monkeypatch,
    get_only,
):
    output = configured.parent / "rejected.plist"
    monkeypatch.setattr(
        cli, "google_client", lambda *_: pytest.fail("unexpected client")
    )
    flags = ["--get-only"] if get_only else []
    with pytest.raises(GradebookError, match="GET-only mode and all runtime pins"):
        await cli.execute(
            args(
                configured,
                *flags,
                "launch-agent",
                "--output",
                str(output),
                "--runtime-pin",
                str(configured.parent / "role.json"),
            )
        )
    assert not output.exists()


@pytest.mark.parametrize("changed", [False, True])
def test_launcher_executes_only_its_reviewed_bootstrap_bytes(tmp_path, changed):
    launcher = runpy.run_path(str(ROOT / "scripts/sdm_macos_role_launcher.py"))
    bootstrap = tmp_path / "scripts/sdm_macos_role_runtime.py"
    bootstrap.parent.mkdir()
    reviewed = b'print("fixture bootstrap started")'
    bootstrap.write_bytes(reviewed + (b"\n" if changed else b""))
    cmd = launcher["role_arguments"](
        tmp_path,
        tmp_path / "role.json",
        "1" * 64,
        tmp_path / "release.json",
        "2" * 64,
        hashlib.sha256(reviewed).hexdigest(),
        "archive",
        ["--help"],
    )
    # Exercise the exact stored -c prelude with the CI interpreter on every OS
    # that implements the macOS no-follow file open used by this launcher.
    if not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("requires no-follow file open")
    result = subprocess.run([sys.executable, *cmd[1:]], capture_output=True, text=True)
    if changed:
        assert result.returncode and "HELD" in result.stderr
        assert not result.stdout
    else:
        assert (
            result.returncode == 0
            and result.stdout.strip() == "fixture bootstrap started"
        )
