"""Allowlisted local telemetry. No provider text, identities or cell contents."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
STAGES = frozenset(
    {
        "startup",
        "poll",
        "claim",
        "initial_workbook",
        "prepare_core",
        "prepare_advanced",
        "fresh_workbook",
        "grade_batch",
        "readback",
        "verify",
        "finalize",
        "reconcile",
        "release",
    }
)
STATES = frozenset(
    {
        "IDLE",
        "READY",
        "BUSY",
        "CLAIMING",
        "CLAIMED",
        "PREPARED",
        "SENDING",
        "VERIFYING",
        "VERIFIED",
        "UNCERTAIN",
        "HELD",
        "RELEASED",
        "RECONCILED_APPLIED",
        "UNKNOWN",
    }
)
DIFFERENCES = frozenset(
    {
        "workbook_identity",
        "sheet_inventory",
        "sheet_properties",
        "cell_value",
        "cell_format",
        "cell_note",
        "cell_validation",
        "protections",
        "conditional_formats",
        "basic_filter",
        "row_metadata",
        "column_metadata",
    }
)
REASONS = {
    "Workbook changed while preparing; refresh held.": "workbook_changed",
    "Refresh request expired; no grade data was replaced.": "request_expired",
    "Refresh plan expired.": "plan_expired",
    "Native refresh readback differs; preserve evidence and do not retry writes.": "readback_differs",
    "Native output verification failed.": "readback_failed",
    "Google transport failed; no automatic write retry.": "transport_failed",
    "Canvas read failed; previous snapshot retained.": "transport_failed",
    "Canvas snapshot exceeded the time limit; previous snapshot retained.": "snapshot_timeout",
    "Google returned invalid JSON.": "invalid_json",
    "Canvas returned invalid JSON.": "invalid_json",
    "Trusted baseline course or origin differs.": "baseline_differs",
    "Google read stopped: HTTP 429.": "throttled",
    "Google retry delay requires a later attempt.": "retry_deferred",
    "Google workbook read exceeded its time limit; no partial read accepted.": "workbook_timeout",
    "Google response exceeded its size limit.": "read_limit",
    "Google workbook read exceeded its cumulative byte limit.": "read_limit",
    "GET refresh requires bounded configured bindings.": "binding_differs",
    "GET refresh workbook binding differs.": "binding_differs",
    "GET refresh sheet identity or name differs.": "binding_differs",
    "GET or metadata protection differs.": "structure_differs",
    "GET metadata sheet is no longer hidden.": "structure_differs",
    "GET identity headers changed.": "structure_differs",
    "GET data exceeds its mapped grid.": "schema_differs",
    "GET metadata course or baseline differs.": "baseline_differs",
    "GET identity keys are duplicated.": "identity_invalid",
    "Fresh GET snapshot contains duplicate keys.": "identity_invalid",
    "GET refresh contains an invalid request.": "plan_differs",
    "GET refresh requires an explicit row expansion.": "capacity_required",
    "Canonical GET renderer request contract changed.": "renderer_changed",
    "GET baseline course or origin differs.": "baseline_differs",
    "Fresh GET snapshot course or origin differs.": "source_differs",
    "GET verification requires every configured course.": "binding_differs",
    "GET refresh plan binding or provenance differs.": "plan_differs",
    "GET refresh requests differ from canonical projection.": "plan_differs",
    "GET readback differs from its complete snapshot.": "readback_differs",
    "GET refresh native readback differs; never replay writes.": "readback_differs",
    "GET refresh request configuration differs.": "binding_differs",
    "GET refresh request sheet identities differ.": "binding_differs",
    "GET refresh request course or workbook identities differ.": "binding_differs",
    "GET refresh request workbook identity differs.": "binding_differs",
    "GET refresh request metadata identity is unavailable.": "request_identity_unavailable",
    "Existing refresh markers require reconciliation.": "queue_blocked",
    "Existing refresh request has a different mode.": "mode_mismatch",
    "Existing refresh status requires reconciliation.": "queue_blocked",
    "Unresolved refresh requires reconciliation.": "queue_blocked",
    "Another local refresh worker owns this workbook.": "worker_busy",
    "A fresh READY GET-only worker is required before requesting refresh.": "worker_not_ready",
    "GET refresh request readback is uncertain; do not enqueue another request.": "request_uncertain",
}
FAILURES = frozenset(REASONS.values()) | {
    "unknown",
    "transport_timeout",
    "transport_failed",
    "cancelled",
    "none",
}
_context: ContextVar[dict[str, str] | None] = ContextVar(
    "gradebook_diagnostic_context", default=None
)
MAX_LOG_BYTES = 5_000_000
MAX_LOG_RECORD_BYTES = 4096
LOG_HEADER_BYTES = 4096
LOG_TAIL_BYTES = 65_536


def failure_code(error: BaseException | str) -> str:
    if isinstance(error, (httpx.TimeoutException, TimeoutError)):
        return "transport_timeout"
    if isinstance(error, httpx.HTTPError):
        return "transport_failed"
    # Exact matching only; arbitrary exception text is never returned.
    return REASONS.get(str(error), "unknown")


def http_class(status: int | None) -> str:
    if status is None:
        return "no_response"
    if status in {401, 403, 404, 429}:
        return {
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            429: "throttled",
        }[status]
    return {2: "success", 3: "redirect", 4: "client_error", 5: "server_error"}.get(
        status // 100, "other"
    )


def safe_record(event: str, fields: dict[str, Any]) -> dict[str, Any]:
    if event not in {
        "startup",
        "stage_start",
        "stage_end",
        "http",
        "loop",
        "difference",
    }:
        return {}
    result: dict[str, Any] = {
        "v": 1,
        "event": event,
        "at": datetime.now(UTC).isoformat(),
    }
    choices = {
        "component": {"canvas", "google", "worker"},
        "operation": {
            "get",
            "oauth_refresh",
            "oauth_inspect",
            "metadata_read",
            "workbook_read",
            "sheets_batch",
        },
        "stage": STAGES,
        "state": STATES,
        "failure_code": FAILURES,
        "outcome": {"success", "failure", "cancelled"},
        "http_class": {
            http_class(i) for i in (None, 0, 200, 300, 400, 401, 403, 404, 429, 500)
        },
    }
    for key, allowed in choices.items():
        if isinstance(fields.get(key), str) and fields[key] in allowed:
            result[key] = fields[key]
    rid = fields.get("request_id")
    if isinstance(rid, str) and UUID.fullmatch(rid):
        result["request_id"] = rid
    for key in ("duration_ms", "attempt", "dropped"):
        value = fields.get(key)
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and 0 <= value <= 1e12
        ):
            result[key] = round(value, 3)
    for key, size in (
        ("source_revision", 40),
        ("source_digest", 64),
        ("python_digest", 64),
    ):
        value = fields.get(key)
        if isinstance(value, str) and re.fullmatch(
            r"[a-f0-9]{" + str(size) + "}", value
        ):
            result[key] = value
    version = fields.get("python_version")
    if isinstance(version, str) and re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{1,2}", version):
        result["python_version"] = version
    categories = fields.get("difference_categories")
    if isinstance(categories, list):
        result["difference_categories"] = sorted(
            {v for v in categories if isinstance(v, str) and v in DIFFERENCES}
        )
    return result


class Diagnostics:
    """Best-effort bounded private JSONL; telemetry cannot alter write outcomes."""

    def __init__(self, path: Path | None = None) -> None:
        self.path, self.dropped = path, 0
        self.last_failure_stage: str | None = None
        self._startup_record: dict[str, Any] | None = None

    @staticmethod
    def _private_file(descriptor: int) -> os.stat_result:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
        ):
            raise OSError("Telemetry file is not private and regular.")
        return info

    @staticmethod
    def _encoded(record: dict[str, Any]) -> bytes:
        value = (json.dumps(record, sort_keys=True, allow_nan=False) + "\n").encode()
        if len(value) > MAX_LOG_RECORD_BYTES:
            raise OSError("Telemetry record exceeds its bound.")
        return value

    def _rotate(self, descriptor: int) -> int:
        assert self.path is not None
        before = self._private_file(descriptor)
        current = self.path.lstat()
        if (before.st_dev, before.st_ino) != (current.st_dev, current.st_ino):
            raise OSError("Telemetry path changed while rotating.")
        if self._startup_record is None:
            self._startup_record = _latest_startup(self.path)
        name = (
            f"{self.path.stem}.archive-"
            f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}-{uuid.uuid4().hex}"
            f"{self.path.suffix}"
        )
        archive = self.path.with_name(name)
        os.fsync(descriptor)
        # Reserve a new, private archive name exclusively. Atomic rename then
        # replaces only our empty reservation, never a pre-existing archive.
        # Unlike link-then-unlink, interruption cannot leave an active inode
        # aliased to an archive that later appends could accidentally change.
        reservation = os.open(
            archive, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600
        )
        new_descriptor: int | None = None
        directory: int | None = None
        try:
            directory = os.open(self.path.parent, os.O_RDONLY)
            reserved = self._private_file(reservation)
            archived = archive.lstat()
            current = self.path.lstat()
            if (archived.st_dev, archived.st_ino) != (
                reserved.st_dev,
                reserved.st_ino,
            ) or (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino):
                raise OSError("Telemetry path changed while archiving.")
            os.rename(self.path, archive)
            os.fsync(directory)
            new_descriptor = os.open(
                self.path,
                os.O_APPEND | os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                0o600,
            )
            os.fsync(directory)
        except BaseException:
            if new_descriptor is not None:
                os.close(new_descriptor)
            raise
        finally:
            if directory is not None:
                os.close(directory)
            os.close(reservation)
        assert new_descriptor is not None
        return new_descriptor

    def emit(self, event: str, **fields: Any) -> None:
        if self.path is None:
            return
        descriptor: int | None = None
        lock_descriptor: int | None = None
        try:
            record = safe_record(event, {**(_context.get() or {}), **fields})
            if not record:
                return
            encoded = self._encoded(record)
            if event == "startup":
                self._startup_record = record
            parent = self.path.parent
            if any(p.is_symlink() for p in (parent, *parent.parents)):
                raise OSError
            parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = parent.stat()
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise OSError
            lock_descriptor = os.open(
                self.path.with_name(self.path.name + ".lock"),
                os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
                0o600,
            )
            self._private_file(lock_descriptor)
            fcntl.flock(lock_descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            descriptor = os.open(
                self.path,
                os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                0o600,
            )
            info = self._private_file(descriptor)
            if info.st_size + len(encoded) > MAX_LOG_BYTES:
                new_descriptor = self._rotate(descriptor)
                os.close(descriptor)
                descriptor = new_descriptor
                info = self._private_file(descriptor)
            if not info.st_size and event != "startup" and self._startup_record:
                encoded = self._encoded(self._startup_record) + encoded
            if info.st_size + len(encoded) > MAX_LOG_BYTES:
                raise OSError("Telemetry active log exceeds its bound.")
            offset = 0
            while offset < len(encoded):
                written = os.write(descriptor, encoded[offset:])
                if not written:
                    raise OSError("Telemetry append failed.")
                offset += written
        except Exception:
            self.dropped += 1
        finally:
            for opened in (descriptor, lock_descriptor):
                if opened is None:
                    continue
                try:
                    os.close(opened)
                except OSError:
                    self.dropped += 1

    @contextmanager
    def stage(self, stage: str, request_id: str | None = None) -> Iterator[None]:
        fields = dict(_context.get() or {})
        if stage in STAGES:
            fields["stage"] = stage
        if isinstance(request_id, str) and UUID.fullmatch(request_id):
            fields["request_id"] = request_id
        token = _context.set(fields)
        start, outcome, code = time.monotonic(), "success", "none"
        self.emit("stage_start")
        try:
            yield
        except BaseException as error:
            outcome = "failure" if isinstance(error, Exception) else "cancelled"
            code = failure_code(error) if outcome == "failure" else "cancelled"
            if self.last_failure_stage is None:
                self.last_failure_stage = fields.get("stage")
            raise
        finally:
            self.emit(
                "stage_end",
                outcome=outcome,
                failure_code=code,
                duration_ms=(time.monotonic() - start) * 1000,
            )
            _context.reset(token)


def runtime_pin(root: Path) -> dict[str, str]:
    """Capture startup source/interpreter bytes, without emitting filesystem paths."""
    result = {"python_version": ".".join(map(str, sys.version_info[:3]))}
    try:
        files = [
            root / "scripts/sdm_gradebook_worker.py",
            *sorted((root / "src/canvas_mcp/gradebook").glob("*.py")),
        ]
        digest = hashlib.sha256()
        for path in files:
            digest.update(
                path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes()
            )
        result["source_digest"] = digest.hexdigest()
        result["python_digest"] = hashlib.sha256(
            Path(sys.executable).read_bytes()
        ).hexdigest()
        process = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
        revision = process.stdout.strip()
        if process.returncode == 0 and re.fullmatch(r"[a-f0-9]{40}", revision):
            result["source_revision"] = revision
    except (OSError, subprocess.SubprocessError):
        pass
    return result


def _age(value: Any) -> float | None:
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if when.tzinfo is None:
            return None
        return round((datetime.now(UTC) - when).total_seconds(), 3)
    except (AttributeError, TypeError, ValueError):
        return None


def _log_sample(path: Path, *, tail: bool) -> list[bytes]:
    """Bound every read and reject nonprivate or nonregular descriptors."""
    descriptor: int | None = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            return []
        size = LOG_TAIL_BYTES if tail else LOG_HEADER_BYTES
        os.lseek(descriptor, max(0, info.st_size - size) if tail else 0, os.SEEK_SET)
        return os.read(descriptor, size).splitlines()
    except OSError:
        return []
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _log_tail(path: Path) -> list[bytes]:
    return _log_sample(path, tail=True)


def _log_head(path: Path) -> list[bytes]:
    return _log_sample(path, tail=False)


def _latest_startup(path: Path) -> dict[str, Any] | None:
    """Find the last startup in a complete, bounded, stable private log.

    A restart can append its startup between the old header and recent tail.
    Sampling either end cannot establish the latest source pin. Oversized,
    changing or partially written logs provide no startup proof.
    """
    descriptor: int | None = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        before = Diagnostics._private_file(descriptor)
        if before.st_size > MAX_LOG_BYTES:
            return None
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = None
            data = stream.read(MAX_LOG_BYTES + 1)
            after = os.fstat(stream.fileno())
        current = path.lstat()

        def identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
            return (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )

        if (
            len(data) != before.st_size
            or len(data) > MAX_LOG_BYTES
            or (data and not data.endswith(b"\n"))
            or identity(before) != identity(after)
            or identity(before) != identity(current)
        ):
            return None
        for line in reversed(data.splitlines()):
            if not line.strip():
                continue
            record = _saved_record(line)
            # A later append can terminate a previously partial startup line.
            # Skipping that now-invalid line could resurrect an older pin.
            if record is None:
                return None
            if record["event"] == "startup":
                return record
    except OSError:
        return None
    finally:
        if descriptor is not None:
            os.close(descriptor)
    return None


def _saved_record(line: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except (ValueError, UnicodeDecodeError):
        return None
    if (
        not isinstance(value, dict)
        or type(value.get("v")) is not int
        or value["v"] != 1
    ):
        return None
    event = value.get("event")
    if not isinstance(event, str) or _age(value.get("at")) is None:
        return None
    cleaned = safe_record(event, value)
    if not cleaned:
        return None
    cleaned["at"] = value["at"]
    return cleaned


def inspect_journal(
    state_dir: Path, workbook_id: str, request_id: str | None = None
) -> dict[str, Any]:
    """Read-only SQLite URI; never instantiate Store/RefreshJournal or clients."""
    root = state_dir / "refresh-worker"
    path = root / "operations.sqlite3"
    result: dict[str, Any] = {
        "source": "local_journal",
        "worker_running": "unverified",
        "journal_present": path.exists(),
        "ready": False,
        "recent_local_activity": False,
        "requests": [],
    }
    if any(p.is_symlink() for p in (path, root, state_dir)):
        raise ValueError("Diagnostic journal must not be a symlink.")
    if path.exists():
        sidecars = [
            path.with_name(path.name + suffix) for suffix in ("-wal", "-journal")
        ]
        if any(item.exists() for item in sidecars):
            raise ValueError("An active journal requires a consistent snapshot.")
        before = path.stat()
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Diagnostic journal must be a regular file.")
        # Immutable mode cannot create WAL/SHM, including for a closed WAL-mode
        # database. Reject active sidecars and a changing main file around read.
        db = sqlite3.connect(
            path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=5
        )
        try:
            db.execute("PRAGMA query_only=ON")
            query = "SELECT id,status,payload,updated FROM operations WHERE workbook=?"
            parameters: tuple[str, ...] = (workbook_id,)
            if request_id:
                query += " AND id=?"
                parameters += (request_id,)
            else:
                query += " AND status NOT IN ('VERIFIED','RELEASED','RECONCILED_APPLIED')"
            rows = db.execute(
                query + " ORDER BY updated DESC LIMIT 1001", parameters
            ).fetchall()
            if len(rows) > 1000:
                raise ValueError(
                    "Diagnostic request inventory exceeds its supported bound."
                )
            for rid, status, payload, updated in rows:
                if not isinstance(rid, str) or not UUID.fullmatch(rid):
                    raise ValueError(
                        "Diagnostic journal contains an invalid request ID."
                    )
                if request_id and request_id != rid:
                    raise ValueError("Diagnostic journal request identity differs.")
                if not request_id and status in {"VERIFIED", "RELEASED", "RECONCILED_APPLIED"}:
                    continue
                value = json.loads(payload)
                code = value.get("failure_code")
                if not isinstance(code, str) or code not in FAILURES:
                    code = failure_code(value.get("failure_reason", ""))
                item = {
                    "request_id": rid,
                    "state": status if status in STATES else "UNKNOWN",
                    "age_seconds": _age(value.get("request", {}).get("created_at")),
                    "updated_age_seconds": _age(updated),
                }
                if status in {"HELD", "UNCERTAIN"}:
                    item["failure_code"] = code
                    reason = value.get("failure_reason")
                    if isinstance(reason, str) and reason in REASONS:
                        item["failure_reason"] = reason
                    if (
                        isinstance(value.get("failure_stage"), str)
                        and value["failure_stage"] in STAGES
                    ):
                        item["failure_stage"] = value["failure_stage"]
                    categories = value.get("difference_categories")
                    if isinstance(categories, list):
                        item["difference_categories"] = sorted(
                            {
                                v
                                for v in categories
                                if isinstance(v, str) and v in DIFFERENCES
                            }
                        )
                result["requests"].append(item)
        finally:
            db.close()
        after = path.stat()
        if any(item.exists() for item in sidecars) or (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
        ) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("Diagnostic journal changed during its read.")
    states = Counter(item["state"] for item in result["requests"])
    result.update(
        unresolved=sum(
            n for s, n in states.items() if s not in {"VERIFIED", "RELEASED", "RECONCILED_APPLIED"}
        ),
        states=dict(states),
    )
    result["state"] = (
        "UNCERTAIN"
        if "UNCERTAIN" in states
        else (
            "HELD"
            if set(states)
            - {
                "CLAIMING",
                "CLAIMED",
                "PREPARED",
                "SENDING",
                "VERIFYING",
                "VERIFIED",
                "RELEASED",
                "RECONCILED_APPLIED",
            }
            else "IN_PROGRESS"
            if result["unresolved"]
            else "NO_LOCAL_HOLDS"
        )
    )
    log = root / "diagnostics.jsonl"
    if log.exists() and not log.is_symlink():
        startup = _latest_startup(log)
        if startup is not None:
            allowed = safe_record("startup", startup)
            result["startup_pin"] = {
                key: item
                for key, item in allowed.items()
                if key
                in {
                    "source_revision",
                    "source_digest",
                    "python_digest",
                    "python_version",
                }
            }
            result["startup_age_seconds"] = _age(startup.get("at"))
        found_activity = False
        for line in reversed(_log_tail(log)):
            value = _saved_record(line)
            if value is None:
                continue
            if (
                value.get("event")
                in {"loop", "http", "stage_start", "stage_end", "startup"}
                and not found_activity
            ):
                elapsed = _age(value.get("at"))
                result["local_activity_age_seconds"] = elapsed
                result["recent_local_activity"] = (
                    elapsed is not None and 0 <= elapsed <= 180
                )
                found_activity = True
    return result
