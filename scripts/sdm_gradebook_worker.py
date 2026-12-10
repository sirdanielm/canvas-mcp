"""Explicit local worker lifecycle. Canvas remains GET-only in every command."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import plistlib
import re
import runpy
import sys
import uuid
from pathlib import Path
from typing import Any

# canvas_mcp.__init__ imports the server, which can import dotenv-aware config.
# Disable dotenv before the first package import, including import-only use.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DEFAULT_CONFIG = Path.home() / ".config/canvas-authoring/gradebook-worker.json"
COURSES = {"core": "363308", "advanced": "374070"}
ORIGIN = "https://fcps.instructure.com"

from canvas_mcp.gradebook.client import GradebookClient, GradebookError  # noqa: E402
from canvas_mcp.gradebook.diagnostics import (  # noqa: E402
    Diagnostics,
    failure_code,
    inspect_journal,
    runtime_pin,
)
from canvas_mcp.gradebook.google import GoogleSheets  # noqa: E402
from canvas_mcp.gradebook.google_authorize import (  # noqa: E402
    authorize,
    read_private_json,
    write_private_bytes,
    write_private_json,
)
from canvas_mcp.gradebook.native import validate_workbook  # noqa: E402
from canvas_mcp.gradebook.store import Store  # noqa: E402
from canvas_mcp.gradebook.workbook import edits_from_cells  # noqa: E402
from canvas_mcp.gradebook.worker import RefreshJournalBusy, RefreshWorker  # noqa: E402


def bindings() -> dict[str, Any]:
    try:
        value = json.loads((ROOT / "config/sdm-gradebook-workbooks.json").read_text())
        if set(value) != set(COURSES) or any(
            value[k]["course_id"] != v for k, v in COURSES.items()
        ):
            raise ValueError
        if len({b["spreadsheet_id"] for b in value.values()}) != 1:
            raise ValueError
        return dict(value)
    except (OSError, ValueError, KeyError, TypeError):
        raise GradebookError(
            "Canonical gradebook bindings are unavailable or changed."
        ) from None


def _absolute_path(value: Any) -> Path:
    if (
        not isinstance(value, str)
        or not Path(value).is_absolute()
        or Path(value).is_symlink()
    ):
        raise GradebookError("Worker paths must be absolute and must not be symlinks.")
    return Path(value)


def load_config(path: Path) -> dict[str, Any]:
    value = read_private_json(path)
    if (
        set(value)
        != {
            "schema_version",
            "instance_id",
            "credential_path",
            "profile",
            "state_dir",
            "poll_seconds",
        }
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
    ):
        raise GradebookError("Unsupported worker configuration schema.")
    try:
        if str(uuid.UUID(value["instance_id"])) != value["instance_id"]:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise GradebookError("Worker instance ID is invalid.") from None
    _absolute_path(value["credential_path"])
    _absolute_path(value["state_dir"])
    if value["profile"] != "gradebook":
        raise GradebookError("Worker requires the dedicated gradebook OAuth profile.")
    if (
        isinstance(value["poll_seconds"], bool)
        or not isinstance(value["poll_seconds"], int)
        or not 30 <= value["poll_seconds"] <= 300
    ):
        raise GradebookError("Worker polling must be between 30 and 300 seconds.")
    return value


def configure(
    path: Path, credential_path: Path | None = None, state_dir: Path | None = None
) -> dict[str, Any]:
    if path.exists():
        load_config(path)
        return {"state": "CONFIGURED", "existing": True, "started": False}
    credential = credential_path or path.parent / "gradebook-google.json"
    state = state_dir or ROOT / "local_gradebooks"
    _absolute_path(str(credential))
    _absolute_path(str(state))
    value = {
        "schema_version": 1,
        "instance_id": str(uuid.uuid4()),
        "credential_path": str(credential),
        "profile": "gradebook",
        "state_dir": str(state),
        "poll_seconds": 30,
    }
    write_private_json(path, value)
    return {"state": "CONFIGURED", "existing": False, "started": False}


def canvas_client() -> GradebookClient:
    # Imported only for active processing. Doctor/status never fetch Canvas.
    from sdm_canvas_launcher import SERVICE, keychain, read_connection

    try:
        origin = read_connection()
        if origin != ORIGIN:
            raise GradebookError(
                "Canvas connection does not match the fixed course origin."
            )
        token = keychain().get_password(SERVICE, origin)
        if not token:
            raise GradebookError("Canvas Keychain credential is unavailable.")
        return GradebookClient(origin, token)
    except GradebookError:
        raise
    except Exception:
        raise GradebookError(
            "Canvas connection or Keychain access is unavailable."
        ) from None


def google_client(config: dict[str, Any], bound: dict[str, Any]) -> GoogleSheets:
    return GoogleSheets(
        bound["core"]["spreadsheet_id"],
        Path(config["credential_path"]),
        profile=config["profile"],
        sheet_cell_limits={"Unit1 LI Records": 58_000},
        max_chunk_cells=100_000,
        read_interval_seconds=5.0,
    )


async def doctor(
    google: Any, store: Store, bound: dict[str, Any], *, get_only: bool = False
) -> dict[str, Any]:
    raw = await google.read_workbook()
    if get_only:
        from canvas_mcp.gradebook.get_only_refresh import validate_get_workbook

        views = validate_get_workbook(raw, bound)
    else:
        views = validate_workbook(raw, bound)
    summary = {}
    for course in ("core", "advanced"):
        snapshot_id = views[course]["_Sync"].get("B2")
        if not isinstance(snapshot_id, str):
            raise GradebookError("Trusted workbook baseline reference is unavailable.")
        baseline = store.load("snapshot", snapshot_id)
        if (
            baseline.get("course_id") != COURSES[course]
            or baseline.get("origin") != ORIGIN
        ):
            raise GradebookError("Trusted baseline course or origin differs.")
        if get_only:
            cells = views[course]["Canvas"]
            summary[course] = {
                "students": sum(
                    bool(v)
                    for k, v in cells.items()
                    if re.fullmatch(r"A([6-9]|[1-9][0-9]+)", k)
                ),
                "assignments": sum(
                    bool(v)
                    for k, v in cells.items()
                    if re.fullmatch(r"[A-Z]+5", k) and k not in {"A5", "B5"}
                ),
                "pending_edits": None,
                "edit_preserved": True,
            }
        else:
            edits = edits_from_cells(views[course], baseline)
            summary[course] = {
                "students": len(baseline["students"]),
                "assignments": len(baseline["assignments"]),
                "pending_edits": len(edits["edits"]),
            }
    return {
        "state": "READY",
        "summary": summary,
        "canvas_writes": 0,
        "sheets_writes": 0,
        "worker_installed": False,
    }


def local_status(
    config: dict[str, Any], bound: dict[str, Any], request_id: str | None = None
) -> dict[str, Any]:
    """Report local journal state without creating or changing a store."""
    if request_id:
        _request_id(request_id)
    snapshot = inspect_journal(
        Path(config["state_dir"]), bound["core"]["spreadsheet_id"], request_id
    )
    if request_id:
        items = snapshot["requests"]
        result = {
            "state": items[0]["state"] if items else "NOT_FOUND",
            "request_id": request_id,
            "source": "local_journal",
        }
        if items and "failure_reason" in items[0]:
            result["failure_reason"] = items[0]["failure_reason"]
        return result
    return {
        key: snapshot[key]
        for key in ("state", "unresolved", "states", "source", "worker_running")
    }


def _request_id(value: str) -> None:
    try:
        if str(uuid.UUID(value)) != value:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise GradebookError("Refresh request ID must be a canonical UUID.") from None


async def run_loop(worker: Any, poll_seconds: int) -> None:
    failures, previous = 0, None
    diagnostics = getattr(worker, "diagnostics", Diagnostics())
    while True:
        try:
            with diagnostics.stage("poll"):
                result = await worker.step()
            if result.get("state") == "IDLE":
                await worker.heartbeat()
            diagnostics.emit(
                "loop",
                state=result.get("state"),
                request_id=result.get("request_id"),
                dropped=diagnostics.dropped,
            )
            message = json.dumps(result, sort_keys=True)
            if message != previous:
                print(message, flush=True)
                previous = message
            failures = 0
            delay = poll_seconds
        except RefreshJournalBusy:
            # Local mutex contention proves neither a durable hold nor worker
            # liveness. Poll normally; never resend a request or emit READY.
            diagnostics.emit("loop", state="BUSY", failure_code="worker_busy")
            message = json.dumps(
                {"state": "BUSY", "failure_code": "worker_busy", "canvas_writes": 0},
                sort_keys=True,
            )
            if message != previous:
                print(message, flush=True)
                previous = message
            delay = poll_seconds
        except GradebookError as exc:
            diagnostics.emit("loop", state="HELD", failure_code=failure_code(exc))
            print(
                json.dumps(
                    {
                        "state": "HELD",
                        "failure_code": failure_code(exc),
                        "canvas_writes": 0,
                    }
                ),
                flush=True,
            )
            delay = min(300, poll_seconds * 2 ** min(failures, 4))
            failures += 1
        except Exception:
            diagnostics.emit("loop", state="HELD", failure_code="unknown")
            print(
                json.dumps(
                    {
                        "state": "HELD",
                        "error": "Worker stopped this attempt safely; inspect durable status.",
                        "canvas_writes": 0,
                    }
                ),
                flush=True,
            )
            delay = min(300, poll_seconds * 2 ** min(failures, 4))
            failures += 1
        await asyncio.sleep(delay)


def launch_agent(
    path: Path,
    config_path: Path,
    config: dict[str, Any],
    *,
    get_only: bool = False,
    runtime_arguments: list[str] | None = None,
) -> dict[str, Any]:
    """Generate a reviewable template only; never invoke launchctl or install."""
    logs = Path(config["state_dir"]) / "refresh-worker"
    logs.mkdir(parents=True, mode=0o700, exist_ok=True)
    if logs.is_symlink() or logs.stat().st_mode & 0o077:
        raise GradebookError("Worker log directory must be private.")
    value = {
        "Label": "org.sdm.canvas-gradebook-refresh",
        "ProgramArguments": runtime_arguments
        or [
            str(ROOT / ".venv/bin/python"),
            str(ROOT / "scripts/sdm_gradebook_worker.py"),
            "--config",
            str(config_path),
            *(["--get-only"] if get_only else []),
            "run",
        ],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "EnvironmentVariables": {"PYTHON_DOTENV_DISABLED": "1"},
        "StandardOutPath": str(logs / "worker.stdout.log"),
        "StandardErrorPath": str(logs / "worker.stderr.log"),
    }
    write_private_bytes(path, plistlib.dumps(value))
    return {
        "state": "TEMPLATE_READY",
        "template": str(path),
        "installed": False,
        "started": False,
        "next_step": "Review the plist before a separately authorized per-user launchd installation.",
    }


def sealed_get_arguments(
    args: argparse.Namespace, config_path: Path
) -> list[str] | None:
    """Resolve the optional template before opening an external client."""
    values = (
        args.runtime_pin,
        args.runtime_pin_sha256,
        args.runtime_release_manifest,
        args.runtime_release_sha256,
        args.runtime_bootstrap_sha256,
    )
    if all(value is None for value in values):
        return None
    if not args.get_only or any(value is None for value in values):
        raise GradebookError(
            "A sealed worker template requires GET-only mode and all runtime pins."
        )
    # This is template generation from the reviewed installation checkout.
    # Direct script execution and module-based test runners use different sys.path.
    launcher = runpy.run_path(str(ROOT / "scripts/sdm_macos_role_launcher.py"))
    try:
        return launcher["role_arguments"](
            ROOT, *values, "get", ["--config", str(config_path), "--get-only", "run"]
        )
    except ValueError as exc:
        raise GradebookError(str(exc)) from None


async def execute(args: argparse.Namespace) -> dict[str, Any]:
    path = args.config.expanduser().absolute()
    runtime_arguments = (
        sealed_get_arguments(args, path) if args.command == "launch-agent" else None
    )
    if args.command == "configure":
        return configure(path, args.credential_path, args.state_dir)
    config = load_config(path)
    if args.command == "authorize":
        return await authorize(
            args.client_config.expanduser().absolute(),
            Path(config["credential_path"]),
            config["profile"],
        )
    bound = bindings()
    if args.command == "diagnostics":
        if args.request_id:
            _request_id(args.request_id)
        return inspect_journal(
            Path(config["state_dir"]), bound["core"]["spreadsheet_id"], args.request_id
        )
    if args.command == "status":
        return local_status(config, bound, args.request_id)
    if args.command == "request" and not args.get_only:
        raise GradebookError("Requesting a fresh mirror requires --get-only.")
    if args.command in {"reconcile", "release-held", "reconcile-proposal-drift"}:
        _request_id(args.request_id)
    if args.command == "release-held" and not args.confirm:
        raise GradebookError("Releasing a held queue request requires --confirm.")
    google = google_client(config, bound)
    diagnostics = (
        Diagnostics(Path(config["state_dir"]) / "refresh-worker/diagnostics.jsonl")
        if args.command in {"once", "run"}
        else Diagnostics()
    )
    google.diagnostics = diagnostics
    if diagnostics.path is not None:
        diagnostics.emit("startup", **runtime_pin(ROOT))
    canvas = None
    try:
        store = Store(Path(config["state_dir"]))
        if args.command == "request":
            from canvas_mcp.gradebook.get_refresh_request import request_get_refresh

            return dict(
                await request_get_refresh(google, store, bound, config["instance_id"])
            )
        if args.command in {"doctor", "launch-agent", "once", "run"}:
            with diagnostics.stage("startup"):
                ready = (
                    await doctor(google, store, bound, get_only=True)
                    if args.get_only
                    else await doctor(google, store, bound)
                )
            if args.command == "doctor":
                return ready
            if args.command == "launch-agent":
                return launch_agent(
                    args.output.expanduser().absolute(),
                    path,
                    config,
                    get_only=args.get_only,
                    runtime_arguments=runtime_arguments,
                )
        canvas = canvas_client() if args.command in {"once", "run"} else None
        if canvas is not None:
            canvas.diagnostics = diagnostics
        worker = (
            RefreshWorker(
                google, canvas, store, bound, config["instance_id"], get_only=True
            )
            if args.get_only
            else RefreshWorker(google, canvas, store, bound, config["instance_id"])
        )
        worker.diagnostics = diagnostics
        if args.command == "once":
            result = await worker.step()
            if result.get("state") == "IDLE":
                await worker.heartbeat()
            return dict(result)
        if args.command == "run":
            await run_loop(worker, config["poll_seconds"])
            return {"state": "STOPPED"}
        if args.command == "reconcile":
            return dict(await worker.reconcile(args.request_id))
        if args.command == "reconcile-proposal-drift":
            return dict(await worker.reconcile_get_proposal_drift(
                args.request_id, args.confirm_digest,
            ))
        if args.command == "release-held":
            return dict(await worker.release_held(args.request_id))
        raise GradebookError("Unsupported worker command.")
    finally:
        await google.close()
        if canvas is not None:
            await canvas.close()


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    result.add_argument(
        "--get-only",
        action="store_true",
        help="Refresh only protected GET tabs; preserve all EDIT fields and baselines",
    )
    commands = result.add_subparsers(dest="command", required=True)
    setup = commands.add_parser(
        "configure", help="Create private config; do not start the worker"
    )
    setup.add_argument("--credential-path", type=Path)
    setup.add_argument("--state-dir", type=Path)
    auth = commands.add_parser(
        "authorize", help="Explicitly open browser for your own Desktop OAuth client"
    )
    auth.add_argument("--client-config", type=Path, required=True)
    commands.add_parser(
        "doctor", help="Read Google workbook and validate local baselines"
    )
    commands.add_parser("once", help="Process at most one queued refresh")
    commands.add_parser(
        "request", help="Queue one GET-only refresh for the READY installed worker"
    )
    commands.add_parser(
        "run", help="Run locally while this process is active; no installation"
    )
    status = commands.add_parser("status", help="Read aggregate local journal state")
    status.add_argument("--request-id")
    diagnostic = commands.add_parser(
        "diagnostics",
        help="Read local journal/telemetry only; no network, credentials, state or permission writes",
    )
    diagnostic.add_argument("--request-id")
    reconcile = commands.add_parser(
        "reconcile",
        help="Read back an existing uncertain operation; never resend grade data",
    )
    reconcile.add_argument("request_id")
    proposal = commands.add_parser(
        "reconcile-proposal-drift",
        help="Review or close an applied GET with only later proposal-tab differences",
    )
    proposal.add_argument("request_id")
    proposal.add_argument("--confirm-digest")
    release = commands.add_parser(
        "release-held",
        help="Explicitly release a pre-send hold; never uncertain writes",
    )
    release.add_argument("request_id")
    release.add_argument("--confirm", action="store_true")
    launch = commands.add_parser(
        "launch-agent",
        help="After a successful doctor check, generate a plist without installing",
    )
    launch.add_argument("--output", type=Path, required=True)
    launch.add_argument("--runtime-pin", type=Path)
    launch.add_argument("--runtime-pin-sha256")
    launch.add_argument("--runtime-release-manifest", type=Path)
    launch.add_argument("--runtime-release-sha256")
    launch.add_argument("--runtime-bootstrap-sha256")
    return result


def main(argv: list[str] | None = None) -> int:
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    try:
        result = asyncio.run(execute(parser().parse_args(argv)))
        print(json.dumps(result, sort_keys=True))
        return 0
    except GradebookError as exc:
        print(
            json.dumps(
                {"state": "HELD", "failure_code": failure_code(exc), "canvas_writes": 0}
            ),
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print(json.dumps({"state": "STOPPED", "durable_operations_retained": True}))
        return 0
    except Exception:
        print(
            json.dumps(
                {
                    "state": "HELD",
                    "error": "Worker setup or execution failed safely; inspect configuration and durable status.",
                    "canvas_writes": 0,
                }
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
